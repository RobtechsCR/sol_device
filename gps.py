import builtins
import importlib.util
import os
import subprocess
import sys
import time
import traceback

SCRIPT_NOMBRE = "gps.py"
OMITIR_INSTALACION = {"wiringpi", "evdev"}
SCRIPTS_SERVICIO = {
	"gps.py", "gpio.py", "sql.py", "webservice.py",
	"updater.py", "nfc.py", "data_device.py",
}
ALIAS_PIP = {"serial": "pyserial"}
DESTINO_AVISO = "50687465171"
SISTEMA_AVISO = "SOL_DEVICE"
CHATBOT_DB = "chatbot"
SOS_DB_FILE = "/home/orangepi/Documents/sos_db.txt"
SOS_DB_HOST = "45.32.7.136"
SOS_DB_PORT = 3306
SOS_DB_USER = "EROBLES"
SOS_DB_PASSWORD = "LopezM5825"
SOS_DB_NAME = "sos"
_aviso_pendiente = None
_aviso_enviado = False
_importando = False
_import_original = getattr(builtins, "_sol_device_import_original", builtins.__import__)


def modulo_raiz(nombre):
	if not nombre:
		return ""
	return str(nombre).split(".", 1)[0]


def paquete_pip(nombre):
	raiz = modulo_raiz(nombre)
	return ALIAS_PIP.get(raiz, raiz)


def es_biblioteca_estandar(nombre):
	raiz = modulo_raiz(nombre)
	if not raiz or raiz.startswith("_"):
		return True
	if raiz in sys.builtin_module_names:
		return True
	return raiz in getattr(sys, "stdlib_module_names", ())


def debe_instalar(nombre, nivel=0):
	if nivel:
		return False
	raiz = modulo_raiz(nombre)
	if not raiz or raiz in OMITIR_INSTALACION or es_biblioteca_estandar(raiz):
		return False
	try:
		encontrado = importlib.util.find_spec(raiz) is not None
	except (ImportError, ValueError, ModuleNotFoundError):
		encontrado = False
	return not encontrado


def ejecutar_comando(comando):
	entorno = os.environ.copy()
	entorno["DEBIAN_FRONTEND"] = "noninteractive"
	opciones = {"env": entorno}
	if "--version" in comando:
		opciones["stdout"] = subprocess.DEVNULL
		opciones["stderr"] = subprocess.DEVNULL
	subprocess.check_call(comando, **opciones)


def asegurar_pip(ejecutar=None):
	ejecutar = ejecutar or ejecutar_comando
	try:
		ejecutar([sys.executable, "-m", "pip", "--version"])
	except Exception:
		ejecutar(["apt-get", "install", "-y", "python3-pip"])


def instalar_modulo(nombre, ejecutar=None):
	ejecutar = ejecutar or ejecutar_comando
	asegurar_pip(ejecutar)
	ejecutar([sys.executable, "-m", "pip", "install", paquete_pip(nombre)])


def asegurar_sos_db(path=None):
	path = path or SOS_DB_FILE
	texto = ""
	try:
		with open(path, "r") as handle:
			texto = handle.read()
	except OSError:
		texto = ""
	datos = {}
	for line in texto.splitlines():
		line = line.strip()
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, value = line.split("=", 1)
		datos[key.strip().lower()] = value.strip()
	if datos.get("user"):
		return
	datos["host"] = datos.get("host") or SOS_DB_HOST
	datos["port"] = datos.get("port") or str(SOS_DB_PORT)
	datos["user"] = SOS_DB_USER
	datos["password"] = datos.get("password") or SOS_DB_PASSWORD
	datos["database"] = datos.get("database") or SOS_DB_NAME
	directorio = os.path.dirname(path)
	try:
		if directorio:
			os.makedirs(directorio, exist_ok=True)
		contenido = "".join("%s=%s\n" % (key, datos[key]) for key in ("host", "port", "user", "password", "database"))
		fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
		with os.fdopen(fd, "w") as handle:
			handle.write(contenido)
	except OSError:
		return


def config_chatbot():
	asegurar_sos_db(SOS_DB_FILE)
	config = {
		"host": SOS_DB_HOST,
		"port": SOS_DB_PORT,
		"user": "",
		"password": "",
		"database": CHATBOT_DB,
	}
	try:
		with open(SOS_DB_FILE, "r") as handle:
			texto = handle.read()
	except OSError:
		return config
	for line in texto.splitlines():
		line = line.strip()
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, value = line.split("=", 1)
		key = key.strip().lower()
		value = value.strip()
		if key == "port" and value:
			try:
				config["port"] = int(value)
			except ValueError:
				pass
		elif key in ("host", "user", "password"):
			config[key] = value
	return config


def enviar_aviso(mensaje, conectar=None, importar=None):
	global _aviso_pendiente, _aviso_enviado
	_aviso_pendiente = mensaje
	if _aviso_enviado:
		return True
	importar = importar or _import_original
	try:
		pymysql = importar("pymysql")
	except ImportError:
		print(mensaje)
		return False
	try:
		config = config_chatbot()
		if not config.get("user"):
			raise RuntimeError("Falta el usuario de MySQL en " + SOS_DB_FILE)
		if conectar is None:
			conexion = pymysql.connect(
				host=config["host"],
				port=int(config["port"]),
				user=config["user"],
				password=config["password"],
				database=config["database"],
				connect_timeout=5,
				autocommit=True,
				charset="utf8mb4",
			)
		else:
			conexion = conectar(config)
		try:
			cursor = conexion.cursor()
			cursor.execute(
				"INSERT INTO mensajes_automaticos (Destino, Mensaje, Estado, Sistema) VALUES (%s, %s, %s, %s)",
				(DESTINO_AVISO, mensaje, 0, SISTEMA_AVISO),
			)
			confirmar = getattr(conexion, "commit", None)
			if confirmar:
				confirmar()
			cerrar = getattr(cursor, "close", None)
			if cerrar:
				cerrar()
		finally:
			conexion.close()
		_aviso_enviado = True
		_aviso_pendiente = None
		return True
	except Exception as error:
		print(mensaje)
		print(error)
		return False


def texto_fallo(nombre, error):
	return SCRIPT_NOMBRE + " " + modulo_raiz(nombre) + ": " + str(error)


def importar_con_instalacion(original, nombre, globales, locales, fromlist, nivel, ejecutar=None, esperar=None, avisar=None, intentos=None):
	global _importando
	try:
		return original(nombre, globales, locales, fromlist, nivel)
	except ImportError:
		if _importando or not debe_instalar(nombre, nivel):
			raise
		avisar = avisar or enviar_aviso
		esperar = esperar or time.sleep
		notificado = False
		_importando = True
		try:
			while True:
				try:
					instalar_modulo(nombre, ejecutar)
					resultado = original(nombre, globales, locales, fromlist, nivel)
					if _aviso_pendiente and not _aviso_enviado:
						avisar(_aviso_pendiente)
					return resultado
				except Exception as error:
					texto = texto_fallo(nombre, error)
					print(texto)
					if not notificado:
						avisar(texto)
						notificado = True
					elif _aviso_pendiente and not _aviso_enviado:
						avisar(_aviso_pendiente)
					if intentos is not None:
						intentos -= 1
						if intentos <= 0:
							raise
					esperar(60)
		finally:
			_importando = False


def pedido_por_script():
	propios = {
		"gancho_import", "importar_con_instalacion", "enviar_aviso",
		"debe_instalar", "instalar_modulo", "asegurar_pip", "pedido_por_script",
	}
	for frame in reversed(traceback.extract_stack()[:-1]):
		if frame.name in propios:
			continue
		archivo = frame.filename.replace("\\", "/").rsplit("/", 1)[-1]
		return archivo in SCRIPTS_SERVICIO
	return False


def gancho_import(name, globals=None, locals=None, fromlist=(), level=0):
	if not pedido_por_script():
		return _import_original(name, globals, locals, fromlist, level)
	return importar_con_instalacion(
		_import_original, name, globals, locals, fromlist, level
	)


def activar_gancho():
	if getattr(builtins, "_sol_device_gancho", False):
		return
	builtins._sol_device_import_original = builtins.__import__
	builtins._sol_device_gancho = True
	builtins.__import__ = gancho_import


activar_gancho()

import os
import select
import time

import pynmea2
import serial
import serial.tools.list_ports
from geopy.distance import geodesic
from serial.serialutil import SerialException

BASE_DIR = "/home/orangepi/Documents"
GPS_FILE = os.path.join(BASE_DIR, "gps.txt")
KM_FILE = os.path.join(BASE_DIR, "km.txt")
UNIDAD_FILE = os.path.join(BASE_DIR, "unidad_srv.txt")
PREFERRED_PORT = "/dev/ttyACM0"
EDAD_FIX_RECIENTE = 60
AVISO_SIN_FIX_S = 3600
REINTENTO_AVISO_S = 300
SILENCIO_REABRIR_S = 20
LAT_MIN = 8.0
LAT_MAX = 11.25
LON_MIN = -85.98
LON_MAX = -82.50
SALTO_BASE_M = 500.0
SALTO_MPS = 40.0
SALTO_VENTANA_S = 120.0

calidadgps = 0
ultimo_fix_epoch = None
ultimo_fix_lat = None
ultimo_fix_lon = None
candidato_fix = None
log_reciente = []
proximo_intento_aviso = 0
aviso_sin_fix_activo = False


_temporales_limpiados = False


def limpiar_temporales(directorio):
	global _temporales_limpiados
	if _temporales_limpiados:
		return
	_temporales_limpiados = True
	try:
		nombres = os.listdir(directorio)
	except OSError:
		return
	limite = time.time() - 60
	for nombre in nombres:
		cuerpo = nombre[3:-4]
		if not (nombre.startswith("tmp") and nombre.endswith(".tmp") and len(cuerpo) == 8 and cuerpo.replace("_", "").isalnum()):
			continue
		ruta = os.path.join(directorio, nombre)
		try:
			if os.path.isfile(ruta) and os.path.getmtime(ruta) < limite:
				os.unlink(ruta)
		except OSError:
			pass


def atomic_write(path, data):
	directorio = os.path.dirname(path) or "."
	os.makedirs(directorio, exist_ok=True)
	limpiar_temporales(directorio)
	try:
		with open(path, "r") as handle:
			igual = handle.read() == data
	except (OSError, ValueError):
		igual = False
	if igual:
		try:
			os.chmod(path, 0o666)
		except OSError:
			pass
		return
	tmp = path + ".tmp"
	fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o666)
	try:
		with os.fdopen(fd, "w") as handle:
			handle.write(data)
			handle.flush()
			os.fsync(handle.fileno())
		os.chmod(tmp, 0o666)
		os.replace(tmp, path)
	except Exception:
		try:
			os.unlink(tmp)
		except OSError:
			pass
		raise




def read_text(path):
	try:
		with open(path, "r") as handle:
			return handle.read()
	except OSError:
		return ""


def get_latitud():
	filedata = read_text(GPS_FILE)
	try:
		if "Latitud:" not in filedata:
			return 0.0
		start = filedata.index("Latitud:") + 8
		end = filedata.index(",", start)
		return float(filedata[start:end])
	except (ValueError, IndexError):
		return 0.0


def get_longitud():
	filedata = read_text(GPS_FILE)
	try:
		if "Longitud: " not in filedata:
			return 0.0
		start = filedata.index("Longitud: ") + 10
		end = filedata.index(",", start)
		return float(filedata[start:end])
	except (ValueError, IndexError):
		return 0.0


def get_km():
	filedata = read_text(KM_FILE).strip()
	if not filedata:
		return 0.0
	try:
		return float(filedata)
	except ValueError:
		return 0.0


def get_coordenadas_dms(coordenada, tipo):
	try:
		print(coordenada, tipo)
		if tipo == 1:
			grados = coordenada[0:2]
			minutos = coordenada[2:4]
			segundos = coordenada[5:len(coordenada) - 1]
		else:
			grados = coordenada[0:3]
			minutos = coordenada[3:5]
			segundos = coordenada[6:len(coordenada) - 1]
		segundos = "0." + str(segundos)
		sec = float(segundos) * 60
		direccion = coordenada[len(coordenada) - 1:]
		return [grados, minutos, str(sec), direccion]
	except Exception:
		print("Datos gps invalidos")
		return []


def dms_a_decimal(grados, minutos, segundos, direccion):
	try:
		dd = float(grados) + float(minutos) / 60 + float(segundos) / (60 * 60)
		if direccion in ("E", "S", "W"):
			dd *= -1
		return dd
	except Exception:
		return 0.0


def calcular_distancia(lat1, lon1, lat2, lon2):
	try:
		punto1 = (float(lat1), float(lon1))
		punto2 = (float(lat2), float(lon2))
		distancia = geodesic(punto1, punto2).meters
		print("Calcular Dist: ", distancia)
		return distancia
	except Exception:
		return 0.0


def find_gps_port():
	if os.path.exists(PREFERRED_PORT):
		return PREFERRED_PORT
	for port in serial.tools.list_ports.comports():
		device = port.device or ""
		if "ttyACM" in device or "ttyUSB" in device:
			return device
	return None


def extraer_epoch(texto, marca):
	if marca not in texto:
		return None
	resto = texto.split(marca, 1)[1].strip().split()
	if not resto:
		return None
	try:
		return int(float(resto[0]))
	except ValueError:
		return None


def en_costa_rica(latitud, longitud):
	try:
		latitud = float(latitud)
		longitud = float(longitud)
	except (TypeError, ValueError):
		return False
	if latitud != latitud or longitud != longitud:
		return False
	return LAT_MIN <= latitud <= LAT_MAX and LON_MIN <= longitud <= LON_MAX


def anotar_log(texto):
	linea = " ".join(str(texto).split())[:160]
	if not linea:
		return
	if log_reciente and log_reciente[-1] == linea:
		return
	log_reciente.append(linea)
	del log_reciente[:-6]


def ruta_aviso():
	return os.path.join(os.path.dirname(GPS_FILE) or ".", "gps_aviso.txt")


def leer_unidad():
	try:
		with open(UNIDAD_FILE, "r") as handle:
			for line in handle:
				texto = line.strip()
				if texto:
					return texto
	except OSError:
		return ""
	return ""


def hora_cr(epoch):
	return time.strftime("%Y-%m-%d %H:%M", time.gmtime(epoch - 6 * 3600))


def texto_sin_fix(unidad, desde, detalle):
	texto = "Bus %s: gps sin fix desde %s. %s" % (
		unidad or "sin unidad",
		hora_cr(desde),
		detalle,
	)
	return texto[:320]


def abrir_chatbot(conectar=None, importar=None):
	importar = importar or _import_original
	if conectar is None:
		pymysql = importar("pymysql")
		config = config_chatbot()
		if not config.get("user"):
			raise RuntimeError("Falta el usuario de MySQL en " + SOS_DB_FILE)
		return pymysql.connect(
			host=config["host"],
			port=int(config["port"]),
			user=config["user"],
			password=config["password"],
			database=CHATBOT_DB,
			connect_timeout=5,
			read_timeout=8,
			write_timeout=8,
			autocommit=True,
			charset="utf8mb4",
		)
	return conectar({"database": CHATBOT_DB})


def enviar_mensaje_gps(mensaje, conectar=None, importar=None):
	try:
		conexion = abrir_chatbot(conectar, importar)
	except Exception as error:
		print(mensaje)
		print(error)
		return False
	try:
		cursor = conexion.cursor()
		cursor.execute(
			"INSERT INTO mensajes_automaticos (Destino, Mensaje, Estado, Sistema) VALUES (%s, %s, %s, %s)",
			(DESTINO_AVISO, mensaje, 0, SISTEMA_AVISO),
		)
		confirmar = getattr(conexion, "commit", None)
		if confirmar:
			confirmar()
		cerrar = getattr(cursor, "close", None)
		if cerrar:
			cerrar()
	except Exception as error:
		print(mensaje)
		print(error)
		return False
	finally:
		try:
			conexion.close()
		except Exception:
			pass
	return True


def inicio_sin_fix(texto, ahora):
	fix = extraer_epoch(texto, "Fix:")
	if fix is not None:
		return fix
	desde = extraer_epoch(texto, "Desde:")
	if desde is not None:
		return desde
	return ahora


def asegurar_desde(texto, ahora):
	if "Fix:" in texto or "Desde:" in texto:
		return texto
	if texto.strip():
		nuevo = texto.rstrip() + "\nDesde:" + str(int(ahora))
	else:
		nuevo = "Sin fix\nDesde:" + str(int(ahora))
	try:
		atomic_write(GPS_FILE, nuevo)
	except OSError as error:
		print("No se pudo marcar el gps sin fix", error)
		return texto
	return nuevo


def escapar_like(texto):
	return str(texto).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def ultimo_aviso_gps(unidad, conectar=None, importar=None):
	unidad = unidad or "sin unidad"
	perdida = "Bus %s: gps sin fix" % unidad
	recuperado = "Bus %s: gps con fix valido" % unidad
	conexion = abrir_chatbot(conectar, importar)
	try:
		cursor = conexion.cursor()
		cursor.execute(
			"SELECT Mensaje FROM mensajes_automaticos "
			"WHERE Destino = %s AND Sistema = %s "
			"AND (Mensaje LIKE %s ESCAPE '\\\\' OR Mensaje LIKE %s ESCAPE '\\\\') "
			"ORDER BY Id DESC LIMIT 1",
			(
				DESTINO_AVISO,
				SISTEMA_AVISO,
				escapar_like(perdida) + "%",
				escapar_like(recuperado) + "%",
			),
		)
		fila = cursor.fetchone()
		cerrar = getattr(cursor, "close", None)
		if cerrar:
			cerrar()
	finally:
		try:
			conexion.close()
		except Exception:
			pass
	if not fila:
		return None
	mensaje = fila[0]
	if isinstance(mensaje, bytes):
		mensaje = mensaje.decode("utf-8", "replace")
	mensaje = str(mensaje)
	if mensaje.startswith(perdida):
		return "sin-fix"
	if mensaje.startswith(recuperado):
		return "con-fix"
	return None


def marca_aviso_en_gps(texto):
	for linea in texto.splitlines():
		if linea.strip() == "Aviso:sin-fix":
			return True
	return False


def aviso_sin_fix_pendiente():
	global aviso_sin_fix_activo
	if read_text(ruta_aviso()).strip() == "sin-fix":
		aviso_sin_fix_activo = True
		return True
	if marca_aviso_en_gps(read_text(GPS_FILE)):
		aviso_sin_fix_activo = True
		return True
	if aviso_sin_fix_activo:
		marcar_aviso_sin_fix()
		return True
	return False


def marcar_gps_sin_fix():
	texto = read_text(GPS_FILE)
	if not texto or marca_aviso_en_gps(texto):
		return
	try:
		atomic_write(GPS_FILE, texto.rstrip() + "\nAviso:sin-fix\n")
	except OSError as error:
		print(error)


def quitar_marca_gps():
	texto = read_text(GPS_FILE)
	if not marca_aviso_en_gps(texto):
		return
	lineas = [linea for linea in texto.splitlines() if linea.strip() != "Aviso:sin-fix"]
	nuevo = "\n".join(lineas)
	if nuevo:
		nuevo += "\n"
	try:
		atomic_write(GPS_FILE, nuevo)
	except OSError as error:
		print(error)


def marcar_aviso_sin_fix():
	global aviso_sin_fix_activo
	aviso_sin_fix_activo = True
	try:
		atomic_write(ruta_aviso(), "sin-fix\n")
	except OSError as error:
		print(error)
	marcar_gps_sin_fix()


def olvidar_aviso():
	global aviso_sin_fix_activo
	aviso_sin_fix_activo = False
	try:
		os.unlink(ruta_aviso())
	except OSError:
		pass
	quitar_marca_gps()


def vigilar_sin_fix(ahora=None, enviar=None, consultar=None):
	global proximo_intento_aviso
	ahora = time.time() if ahora is None else ahora
	try:
		texto = read_text(GPS_FILE)
		fix = extraer_epoch(texto, "Fix:")
		if fix is not None and 0 <= ahora - fix < AVISO_SIN_FIX_S:
			return False
		texto = asegurar_desde(texto, ahora)
		inicio = inicio_sin_fix(texto, ahora)
		if ahora - inicio < AVISO_SIN_FIX_S:
			return False
		if aviso_sin_fix_pendiente():
			return False
		if ahora < proximo_intento_aviso:
			return False
		consultar = consultar or ultimo_aviso_gps
		try:
			ultimo = consultar(leer_unidad())
		except Exception as error:
			print("No se pudo revisar el aviso del gps", error)
			proximo_intento_aviso = ahora + REINTENTO_AVISO_S
			return False
		if ultimo == "sin-fix":
			marcar_aviso_sin_fix()
			proximo_intento_aviso = 0
			return False
		detalle = " | ".join(log_reciente[-3:]) or "sin datos del gps"
		mensaje = texto_sin_fix(leer_unidad(), inicio, detalle)
		enviar = enviar or enviar_mensaje_gps
		if enviar(mensaje):
			marcar_aviso_sin_fix()
			proximo_intento_aviso = 0
			return True
		proximo_intento_aviso = ahora + REINTENTO_AVISO_S
		return False
	except Exception as error:
		print("No se pudo vigilar el gps", error)
		return False


def texto_fix_valido(unidad, cuando, latitud, longitud):
	texto = "Bus %s: gps con fix valido %s. %.5f,%.5f" % (
		unidad or "sin unidad",
		hora_cr(cuando),
		float(latitud),
		float(longitud),
	)
	return texto[:320]


def avisar_fix_recuperado(latitud, longitud, ahora=None, enviar=None, consultar=None):
	global proximo_intento_aviso
	ahora = time.time() if ahora is None else ahora
	if not aviso_sin_fix_pendiente():
		consultar = consultar or ultimo_aviso_gps
		try:
			ultimo = consultar(leer_unidad())
		except Exception as error:
			print("No se pudo revisar el aviso del gps", error)
			return False
		if ultimo != "sin-fix":
			return False
		marcar_aviso_sin_fix()
	if ahora < proximo_intento_aviso:
		return False
	mensaje = texto_fix_valido(leer_unidad(), ahora, latitud, longitud)
	enviar = enviar or enviar_mensaje_gps
	try:
		if enviar(mensaje):
			olvidar_aviso()
			proximo_intento_aviso = 0
			return True
	except Exception as error:
		print("No se pudo avisar el fix", error)
	proximo_intento_aviso = ahora + REINTENTO_AVISO_S
	return False


def cargar_baseline():
	global ultimo_fix_epoch, ultimo_fix_lat, ultimo_fix_lon
	if ultimo_fix_epoch is not None:
		return
	texto = read_text(GPS_FILE)
	epoch = extraer_epoch(texto, "Fix:")
	latitud = get_latitud()
	longitud = get_longitud()
	if epoch is None or not en_costa_rica(latitud, longitud):
		return
	ultimo_fix_epoch = epoch
	ultimo_fix_lat = latitud
	ultimo_fix_lon = longitud


def tiene_fix(msg):
	tipo = getattr(msg, "sentence_type", "")
	if tipo in ("RMC", "GLL"):
		return getattr(msg, "status", "") == "A"
	if tipo == "GGA":
		try:
			return int(msg.gps_qual) in (1, 2, 3, 4, 5)
		except (TypeError, ValueError):
			return False
	if tipo == "GNS":
		modo = str(getattr(msg, "mode_indicator", "") or "")
		return bool(modo) and modo[0] in ("A", "D", "P", "R", "F")
	return False


def es_posicion(msg):
	return getattr(msg, "sentence_type", "") in ("RMC", "GGA", "GLL", "GNS")


def salto_imposible(latitud, longitud, ahora):
	if ultimo_fix_epoch is None or ultimo_fix_lat is None or ultimo_fix_lon is None:
		return False
	edad = ahora - ultimo_fix_epoch
	if edad < 0 or edad > SALTO_VENTANA_S:
		return False
	metros = calcular_distancia(latitud, longitud, ultimo_fix_lat, ultimo_fix_lon)
	return metros > SALTO_BASE_M + SALTO_MPS * edad


def confirmar_fix(latitud, longitud, ahora):
	global candidato_fix
	latitud = float(latitud)
	longitud = float(longitud)
	if candidato_fix is not None:
		edad = ahora - candidato_fix[2]
		if 0 <= edad <= 5:
			if calcular_distancia(latitud, longitud, candidato_fix[0], candidato_fix[1]) <= 100:
				candidato_fix = None
				return True
	candidato_fix = (latitud, longitud, ahora)
	return False


def motivo_rechazo(latitud, longitud, ahora):
	try:
		latitud = float(latitud)
		longitud = float(longitud)
	except (TypeError, ValueError):
		return "coordenada invalida"
	if latitud == 0.0 and longitud == 0.0:
		return "coordenada en cero"
	if not en_costa_rica(latitud, longitud):
		return "descartado fuera de Costa Rica %.5f,%.5f" % (latitud, longitud)
	if salto_imposible(latitud, longitud, ahora):
		return "descartado salto imposible %.5f,%.5f" % (latitud, longitud)
	return ""


def format_gps(latitud, longitud, velocidad, epoch=None):
	if epoch is None:
		epoch = time.time()
	cuerpo = "Latitud:" + str(latitud) + ",Longitud: " + str(longitud) + ",Velocidad: " + str(velocidad)
	return cuerpo + "\nFix:" + str(int(epoch))


def write_position(latitud, longitud, velocidad, km_acumulado, km_minimo, epoch):
	texto = format_gps(latitud, longitud, velocidad, epoch)
	if aviso_sin_fix_activo or marca_aviso_en_gps(read_text(GPS_FILE)):
		texto += "\nAviso:sin-fix"
	atomic_write(GPS_FILE, texto)
	if float(km_acumulado) > km_minimo:
		print("Escribe en archivo ", str(km_acumulado))
		atomic_write(KM_FILE, str(km_acumulado))


def actualizar_km(latitud, longitud, velocidad):
	km_previo = get_km()
	km_recorrido = calcular_distancia(latitud, longitud, get_latitud(), get_longitud())
	print(km_recorrido)
	if km_recorrido >= 5 and km_recorrido < 70 and float(velocidad) > 2:
		return float(km_previo) + float(km_recorrido)
	return float(km_previo)


def update_quality(line):
	global calidadgps
	if "GGA" not in line:
		return
	try:
		msg = pynmea2.parse(line)
		hdop = msg.horizontal_dil
		calidad = msg.gps_qual
		print("Calidad gps ", hdop, calidad)
		if float(calidad) > 0 and float(hdop) < 2:
			calidadgps = float(hdop)
		else:
			calidadgps = 1000
		print("Exactitud gps: ", calidadgps)
	except (pynmea2.ParseError, ValueError, TypeError) as error:
		print(error)


ultima_velocidad = 0.0


def velocidad_de(msg):
	global ultima_velocidad
	kmh = getattr(msg, "spd_over_grnd_kmph", None)
	if kmh not in (None, ""):
		try:
			ultima_velocidad = float(kmh)
			return ultima_velocidad
		except (TypeError, ValueError):
			pass
	nudos = getattr(msg, "spd_over_grnd", None)
	if nudos not in (None, ""):
		try:
			ultima_velocidad = float(nudos) * 1.852
			return ultima_velocidad
		except (TypeError, ValueError):
			pass
	return ultima_velocidad


def guardar_posicion(latitud, longitud, velocidad):
	global ultimo_fix_epoch, ultimo_fix_lat, ultimo_fix_lon
	try:
		latitud = float(latitud)
		longitud = float(longitud)
	except (TypeError, ValueError):
		return
	if latitud == 0.0 and longitud == 0.0:
		return
	print(str(latitud) + ", " + str(longitud))
	print(velocidad)
	try:
		km_acumulado = actualizar_km(latitud, longitud, velocidad)
	except Exception as error:
		print(error)
		km_acumulado = get_km()
	print(km_acumulado)
	epoch = time.time()
	previo = read_text(GPS_FILE)
	fix_previo = extraer_epoch(previo, "Fix:")
	desde = extraer_epoch(previo, "Desde:")
	abierto = aviso_sin_fix_pendiente()
	if fix_previo is not None and epoch - fix_previo >= AVISO_SIN_FIX_S:
		abierto = True
	if fix_previo is None and desde is not None and epoch - desde >= AVISO_SIN_FIX_S:
		abierto = True
	try:
		write_position(latitud, longitud, velocidad, km_acumulado, 0, epoch)
	except OSError as error:
		print("No se pudo escribir gps.txt", error)
		return
	ultimo_fix_epoch = epoch
	ultimo_fix_lat = latitud
	ultimo_fix_lon = longitud
	if abierto:
		avisar_fix_recuperado(latitud, longitud, epoch)


def handle_line(gps, line):
	print(line)
	if "GGA" in line:
		update_quality(line)
		if calidadgps > 2:
			print("GPS Poco Preciso")
			anotar_log("GPS poco preciso")
	try:
		msg = pynmea2.parse(line)
	except (pynmea2.ParseError, ValueError, TypeError) as error:
		print(error)
		return
	if not es_posicion(msg):
		return
	if not tiene_fix(msg):
		anotar_log("sin fix " + str(getattr(msg, "sentence_type", "")))
		return
	latitud = getattr(msg, "latitude", None)
	longitud = getattr(msg, "longitude", None)
	if latitud is None or longitud is None:
		anotar_log("sin coordenadas")
		return
	cargar_baseline()
	ahora = time.time()
	motivo = motivo_rechazo(latitud, longitud, ahora)
	if motivo:
		print(motivo)
		anotar_log(motivo)
		return
	if not confirmar_fix(latitud, longitud, ahora):
		anotar_log("esperando confirmacion")
		return
	guardar_posicion(latitud, longitud, velocidad_de(msg))


def run_session():
	global calidadgps
	port = find_gps_port()
	if not port:
		print("Sin conexion con gps")
		anotar_log("sin puerto gps")
		vigilar_sin_fix()
		return
	print("Open serial port gps", port)
	try:
		gps = serial.Serial(port, baudrate=19200, timeout=1)
	except (SerialException, OSError) as error:
		print("Sin conexion con gps", error)
		anotar_log("no abrio el puerto")
		vigilar_sin_fix()
		return
	calidadgps = 0
	print("Serial Port abierto", port)
	silencio = 0
	try:
		while True:
			try:
				listo, _, _ = select.select([gps.fileno()], [], [], 1.0)
			except (OSError, ValueError) as error:
				print("Conexion Serial con error", error)
				anotar_log("puerto sin lectura")
				vigilar_sin_fix()
				return
			if not listo:
				silencio += 1
				if silencio >= SILENCIO_REABRIR_S:
					print("GPS sin datos, se reabre el puerto")
					anotar_log("sin datos del puerto")
					vigilar_sin_fix()
					return
				continue
			silencio = 0
			try:
				raw = gps.readline()
				if not raw:
					continue
				line = raw.decode("ascii", errors="replace").strip()
				if not line:
					continue
				handle_line(gps, line)
				vigilar_sin_fix()
			except pynmea2.ParseError:
				print("Pynmea2 error")
				continue
			except ValueError as error:
				print("Caught an error: " + str(error))
				continue
			except (SerialException, OSError) as error:
				print("Conexion Serial con error, puerto cerrado o sin comunicacion con dispositivo")
				print(error)
				anotar_log("puerto cerrado")
				vigilar_sin_fix()
				return
			except Exception as error:
				print(error)
				anotar_log(error)
				continue
	finally:
		try:
			if gps.isOpen():
				gps.close()
		except Exception:
			pass


def main():
	while True:
		try:
			run_session()
		except Exception as error:
			print("Error en sesion GPS", error)
		time.sleep(2)


if __name__ == "__main__":
	main()
