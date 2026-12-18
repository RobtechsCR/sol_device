import builtins
import importlib.util
import os
import subprocess
import sys
import time
import traceback

SCRIPT_NOMBRE = "gpio.py"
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

import datetime
import sqlite3

import threading
from time import sleep

import os

global time_volumen_pe;
time_volumen_pe=80;
global time_volumen_ps;
time_volumen_ps=180;
global pe_validada
pe_validada=0
global pe_validada_ps
pe_validada_ps=0
BASE_DIR = "/home/orangepi/Documents"
DB_PATH = os.path.join(BASE_DIR, "backup.db")
ENTRADAS_PE = os.path.join(BASE_DIR, "data_barras_entradas_pe.txt")
ENTRADAS_PS = os.path.join(BASE_DIR, "data_barras_entradas_ps.txt")
PREDIO_FILE = os.path.join(BASE_DIR, "en_predio.txt")
CONTADORES_PATH = os.path.join(BASE_DIR, "contadores.db")
GPS_FILE = os.path.join(BASE_DIR, "gps.txt")
EDAD_FIX_RECIENTE = 60
LAT_MIN = 8.0
LAT_MAX = 11.25
LON_MIN = -85.98
LON_MAX = -82.50
PUNTOS_PREDIO = (
	(9.904579, -84.127502, 30),
	(9.904741, -84.127053, 60),
	(9.904519, -84.126722, 50),
	(9.904179, -84.126238, 45),
	(9.936817, -84.222903, 100),
	(9.936501, -84.222180, 90),
)
UMBRAL_VELOCIDAD_PREDIO = 10.0
INTERVALO_PREDIO_RAPIDO_S = 15
INTERVALO_PREDIO_LENTO_S = 60
INTERVALO_PREDIO_LOCAL_S = 5
PAUSA_SERVIDOR_PREDIO_S = 15 * 60
SQL_PREDIO = "SELECT esEnPredio(%s, %s)"
UNIDAD_FILE = os.path.join(BASE_DIR, "unidad_srv.txt")
CAMPOS_CONTADOR = (
	"GeneralEntradasPe",
	"GeneralSalidasPe",
	"GeneralEntradasPs",
	"GeneralSalidasPs",
	"GeneralEntradasPe_Predio",
	"GeneralSalidasPe_Predio",
	"GeneralEntradasPs_Predio",
	"GeneralSalidasPs_Predio",
)
CREATE_CONTADORES = """
CREATE TABLE IF NOT EXISTS contadores (
	id INTEGER PRIMARY KEY CHECK (id = 1),
	GeneralEntradasPe INTEGER NOT NULL DEFAULT 0,
	GeneralSalidasPe INTEGER NOT NULL DEFAULT 0,
	GeneralEntradasPs INTEGER NOT NULL DEFAULT 0,
	GeneralSalidasPs INTEGER NOT NULL DEFAULT 0,
	GeneralEntradasPe_Predio INTEGER NOT NULL DEFAULT 0,
	GeneralSalidasPe_Predio INTEGER NOT NULL DEFAULT 0,
	GeneralEntradasPs_Predio INTEGER NOT NULL DEFAULT 0,
	GeneralSalidasPs_Predio INTEGER NOT NULL DEFAULT 0
)
"""
CREATE_PREDIO = """
CREATE TABLE IF NOT EXISTS predio (
	id INTEGER PRIMARY KEY CHECK (id = 1),
	activo INTEGER NOT NULL,
	lat REAL,
	lon REAL,
	epoch REAL NOT NULL
)
"""
PINES_BARRA = {
	"pe": {"se": 11, "ss": 12, "val": 14},
	"ps": {"se": 17, "ss": 19, "val": 20},
}
contador_lock = threading.Lock()
carga_lock = threading.Lock()
contadores_mem = {campo: 0 for campo in CAMPOS_CONTADOR}
contadores_pendientes = {campo: 0 for campo in CAMPOS_CONTADOR}
contadores_cargados = False
contadores_generacion = 0
escritura_async = False
aviso_contadores = threading.Event()
predio_lock = threading.Lock()
predio_activo = False
predio_consultado = False
predio_lat = None
predio_lon = None
predio_epoch = 0.0
predio_modo = "servidor"
predio_ultimo_servidor = 0.0
predio_proximo_local = 0.0
predio_proximo_servidor = 0.0
wiringpi = None
VENTANA_VALIDACION_MS = 2000
SEPARACION_PASAJEROS_MS = 500
RUIDO_MS = 40
PUENTE_MS = 200
VENTANA_SENSOR_MS = 30 * 60 * 1000
MIN_PASOS_SENSOR_MUERTO = 8
SPAN_SENSOR_MUERTO_MS = 25 * 60 * 1000
MIN_RAPIDAS_VENTANA = 30
MIN_MARCAS_DESBALANCE = 20
FACTOR_DESBALANCE = 3
DIFERENCIA_ENTRADA = 15
COOLDOWN_AVISO_MS = 60 * 60 * 1000
REVISION_BARRAS_S = 60
SENSORES_BARRA = ("se", "ss", "val")
NOMBRE_PUERTA = {"pe": "entrada", "ps": "salida"}
NOMBRE_SENSOR = {"se": "SE", "ss": "SS", "val": "VAL"}
ZONA_CR = datetime.timezone(datetime.timedelta(hours=-6))
estado_lock = threading.Lock()
salida_invertida = False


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
	except OSError:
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




def interpretar_predio(value):
	if value is None:
		return None
	if isinstance(value, bool):
		return value
	if isinstance(value, (bytes, bytearray, memoryview)):
		crudo = bytes(value).strip()
		if crudo in (b"\x01", b"1"):
			return True
		if crudo in (b"\x00", b"0", b""):
			return False
		if crudo and len(crudo) <= 8:
			if int.from_bytes(crudo, "little") == 1 or int.from_bytes(crudo, "big") == 1:
				return True
			if int.from_bytes(crudo, "little") == 0 and int.from_bytes(crudo, "big") == 0:
				return False
		try:
			value = crudo.decode("ascii")
		except UnicodeDecodeError:
			return None
	try:
		from decimal import Decimal
		if isinstance(value, Decimal):
			return value == 1
	except Exception:
		pass
	if isinstance(value, (int, float)):
		try:
			numero = float(value)
		except (TypeError, ValueError):
			return None
		if numero != numero:
			return None
		return numero == 1.0
	text = str(value).strip()
	if text in ("True", "true"):
		return True
	if text in ("False", "false"):
		return False
	try:
		numero = float(text)
	except (TypeError, ValueError):
		return None
	if numero != numero:
		return None
	return numero == 1.0


def en_predio():
	with predio_lock:
		return bool(predio_consultado and predio_activo)


def distancia_predio(lat1, lon1, lat2, lon2):
	import math
	p1 = math.radians(lat1)
	p2 = math.radians(lat2)
	dlon = math.radians(lon2 - lon1)
	coseno = math.cos(p1) * math.cos(p2) * math.cos(dlon) + math.sin(p1) * math.sin(p2)
	if coseno > 1.0:
		coseno = 1.0
	elif coseno < -1.0:
		coseno = -1.0
	return 6371000.0 * math.acos(coseno)


def es_en_predio_local(latitud, longitud):
	try:
		latitud = float(latitud)
		longitud = float(longitud)
	except (TypeError, ValueError):
		return False
	if latitud != latitud or longitud != longitud:
		return False
	for lat, lon, margen in PUNTOS_PREDIO:
		if distancia_predio(latitud, longitud, lat, lon) <= margen:
			return True
	return False


def extraer_epoch_gps(texto):
	if "Fix:" not in texto:
		return None
	resto = texto.split("Fix:", 1)[1].strip().split()
	if not resto:
		return None
	try:
		return int(float(resto[0]))
	except ValueError:
		return None


def leer_punto_gps(ahora=None):
	try:
		with open(GPS_FILE, "r") as handle:
			texto = handle.read()
	except OSError:
		return None
	if "Latitud:" not in texto or "Longitud: " not in texto:
		return None
	try:
		lat_start = texto.index("Latitud:") + 8
		lat_end = texto.index(",", lat_start)
		lng_start = texto.index("Longitud: ") + 10
		lng_end = texto.index(",", lng_start)
		latitud = float(texto[lat_start:lat_end].strip())
		longitud = float(texto[lng_start:lng_end].strip())
	except (ValueError, IndexError):
		return None
	if latitud != latitud or longitud != longitud:
		return None
	if not (LAT_MIN <= latitud <= LAT_MAX and LON_MIN <= longitud <= LON_MAX):
		return None
	epoch = extraer_epoch_gps(texto)
	ahora = time.time() if ahora is None else ahora
	if epoch is None or not (0 <= ahora - epoch <= EDAD_FIX_RECIENTE):
		return None
	return latitud, longitud, extraer_velocidad_gps(texto)


def extraer_velocidad_gps(texto):
	marca = "Velocidad: "
	if marca not in texto:
		return None
	try:
		inicio = texto.index(marca) + len(marca)
		token = texto[inicio:].splitlines()[0].split(",")[0].strip()
		velocidad = float(token)
	except (ValueError, IndexError):
		return None
	if velocidad != velocidad:
		return None
	return velocidad


def intervalo_servidor_predio(velocidad):
	try:
		velocidad = float(velocidad)
	except (TypeError, ValueError):
		return INTERVALO_PREDIO_LENTO_S
	if velocidad != velocidad or velocidad <= UMBRAL_VELOCIDAD_PREDIO:
		return INTERVALO_PREDIO_LENTO_S
	return INTERVALO_PREDIO_RAPIDO_S


def consultar_es_en_predio(latitud, longitud, conectar=None):
	try:
		conexion = conectar_mysql(SOS_DB_NAME, conectar=conectar, connect_timeout=2, read_timeout=2)
	except Exception as error:
		print("No se pudo consultar el predio", error)
		return None
	try:
		cursor = conexion.cursor()
		cursor.execute(SQL_PREDIO, (float(latitud), float(longitud)))
		fila = cursor.fetchone()
	except Exception as error:
		print("No se pudo consultar el predio", error)
		return None
	finally:
		try:
			conexion.close()
		except Exception:
			pass
	if not fila:
		return None
	value = fila[0] if not isinstance(fila, dict) else next(iter(fila.values()))
	estado = interpretar_predio(value)
	if estado is None:
		print("Respuesta de predio no reconocida", value)
	return estado


def guardar_estado_predio(activo, latitud, longitud, epoch):
	try:
		con = conectar_archivo(CONTADORES_PATH)
	except sqlite3.Error as error:
		print("No se pudo guardar el predio", error)
		return
	try:
		con.execute(CREATE_PREDIO)
		con.execute(
			"INSERT INTO predio (id, activo, lat, lon, epoch) VALUES (1, ?, ?, ?, ?) "
			"ON CONFLICT(id) DO UPDATE SET activo = excluded.activo, lat = excluded.lat, "
			"lon = excluded.lon, epoch = excluded.epoch",
			(1 if activo else 0, latitud, longitud, epoch),
		)
	except sqlite3.Error as error:
		print("No se pudo guardar el predio", error)
	finally:
		con.close()


def cargar_predio():
	global predio_activo, predio_consultado, predio_lat, predio_lon, predio_epoch
	if not os.path.isfile(CONTADORES_PATH):
		return False
	try:
		con = sqlite3.connect(CONTADORES_PATH, timeout=5)
	except sqlite3.Error:
		return False
	try:
		existe = con.execute(
			"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'predio'"
		).fetchone()
		if not existe:
			return False
		fila = con.execute("SELECT activo, lat, lon, epoch FROM predio WHERE id = 1").fetchone()
	except sqlite3.Error:
		return False
	finally:
		con.close()
	if not fila:
		return False
	with predio_lock:
		predio_activo = int(fila[0]) == 1
		predio_lat = fila[1]
		predio_lon = fila[2]
		predio_epoch = float(fila[3] or 0)
		predio_consultado = True
	return predio_activo


def aplicar_predio(activo, latitud=None, longitud=None, epoch=None):
	global predio_activo, predio_consultado, predio_lat, predio_lon, predio_epoch
	epoch = time.time() if epoch is None else epoch
	with predio_lock:
		predio_activo = bool(activo)
		predio_consultado = True
		predio_lat = latitud
		predio_lon = longitud
		predio_epoch = epoch
	guardar_estado_predio(predio_activo, latitud, longitud, epoch)
	return predio_activo


def anotar_predio(estado, latitud, longitud, ahora, origen):
	global predio_activo, predio_consultado, predio_lat, predio_lon, predio_epoch
	with predio_lock:
		cambio = (not predio_consultado) or predio_activo != bool(estado)
		predio_activo = bool(estado)
		predio_consultado = True
		predio_lat = latitud
		predio_lon = longitud
		predio_epoch = ahora
	if cambio:
		print("En predio " + ("1" if estado else "0") + " " + origen)
	guardar_estado_predio(bool(estado), latitud, longitud, ahora)
	return bool(estado)


def usar_servidor_predio(ahora, velocidad):
	with predio_lock:
		if predio_modo == "local":
			return ahora >= predio_proximo_servidor
		return ahora >= predio_ultimo_servidor + intervalo_servidor_predio(velocidad)


def aceptar_servidor_predio(ahora):
	global predio_modo, predio_ultimo_servidor, predio_proximo_local, predio_proximo_servidor
	with predio_lock:
		predio_modo = "servidor"
		predio_ultimo_servidor = ahora
		predio_proximo_local = 0.0
		predio_proximo_servidor = 0.0


def entrar_local_predio(ahora):
	global predio_modo, predio_proximo_local, predio_proximo_servidor
	with predio_lock:
		if predio_modo != "local":
			print("Predio local")
		predio_modo = "local"
		predio_proximo_servidor = ahora + PAUSA_SERVIDOR_PREDIO_S
		predio_proximo_local = ahora + INTERVALO_PREDIO_LOCAL_S


def aplicar_predio_local(latitud, longitud, ahora):
	global predio_proximo_local
	with predio_lock:
		predio_proximo_local = ahora + INTERVALO_PREDIO_LOCAL_S
	return anotar_predio(
		es_en_predio_local(latitud, longitud), latitud, longitud, ahora, "local",
	)


def refrescar_predio(consultar=None, ahora=None):
	ahora = time.time() if ahora is None else ahora
	punto = leer_punto_gps(ahora)
	if punto is None:
		return en_predio()
	latitud, longitud, velocidad = punto
	consultar = consultar or consultar_es_en_predio
	if usar_servidor_predio(ahora, velocidad):
		estado = None
		try:
			estado = consultar(latitud, longitud)
		except Exception as error:
			print("No se pudo consultar el predio", error)
			estado = None
		if not isinstance(estado, bool):
			estado = interpretar_predio(estado)
		if isinstance(estado, bool):
			aceptar_servidor_predio(ahora)
			return anotar_predio(estado, latitud, longitud, ahora, "servidor")
		entrar_local_predio(ahora)
		return anotar_predio(
			es_en_predio_local(latitud, longitud), latitud, longitud, ahora, "local",
		)
	if predio_modo == "local" and ahora >= predio_proximo_local:
		return aplicar_predio_local(latitud, longitud, ahora)
	return en_predio()


def bucle_predio():
	while True:
		try:
			refrescar_predio()
		except Exception as error:
			print("No se pudo actualizar el predio", error)
		sleep(1)


def reiniciar_conteo():
	global contadores_cargados, contadores_generacion, escritura_async
	global predio_activo, predio_consultado, predio_lat, predio_lon, predio_epoch
	global predio_modo, predio_ultimo_servidor, predio_proximo_local, predio_proximo_servidor
	with contador_lock:
		for campo in CAMPOS_CONTADOR:
			contadores_mem[campo] = 0
			contadores_pendientes[campo] = 0
		contadores_cargados = False
		contadores_generacion = 0
	escritura_async = False
	aviso_contadores.clear()
	with predio_lock:
		predio_activo = False
		predio_consultado = False
		predio_lat = None
		predio_lon = None
		predio_epoch = 0.0
		predio_modo = "servidor"
		predio_ultimo_servidor = 0.0
		predio_proximo_local = 0.0
		predio_proximo_servidor = 0.0


def base_corrupta(error):
	texto = str(error).lower()
	return "malformed" in texto or "not a database" in texto or "disk image" in texto


def apartar_base(path):
	marca = str(int(time.time()))
	for sufijo in ("", "-wal", "-shm"):
		origen = path + sufijo
		if not os.path.exists(origen):
			continue
		destino = path + ".danada." + marca + sufijo
		try:
			os.replace(origen, destino)
			print("Base de contadores apartada en " + destino)
		except OSError as error:
			print("No se pudo apartar la base " + origen, error)


LECTURA_OCUPADA = object()


def conectar_archivo(path):
	os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
	con = sqlite3.connect(path, timeout=1, isolation_level=None)
	con.execute("PRAGMA journal_mode=WAL")
	con.execute("PRAGMA synchronous=FULL")
	con.execute("PRAGMA busy_timeout=1000")
	return con


def leer_tabla_contadores(path):
	if not path or not os.path.isfile(path):
		return None
	try:
		con = sqlite3.connect(path, timeout=1)
		con.execute("PRAGMA busy_timeout=1000")
	except sqlite3.Error as error:
		if base_corrupta(error):
			return None
		return LECTURA_OCUPADA
	try:
		existe = con.execute(
			"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contadores'"
		).fetchone()
		if not existe:
			return None
		fila = con.execute(
			"SELECT " + ", ".join(CAMPOS_CONTADOR) + " FROM contadores WHERE id = 1"
		).fetchone()
		if not fila:
			return None
		return {campo: int(fila[indice]) for indice, campo in enumerate(CAMPOS_CONTADOR)}
	except sqlite3.Error as error:
		if base_corrupta(error):
			return None
		return LECTURA_OCUPADA
	finally:
		con.close()


def escribir_fila_contadores(con, snapshot):
	con.execute(CREATE_CONTADORES)
	fila = con.execute("SELECT id FROM contadores WHERE id = 1").fetchone()
	valores = tuple(int(snapshot[campo]) for campo in CAMPOS_CONTADOR)
	if not fila:
		columnas = ", ".join(CAMPOS_CONTADOR)
		marcas = ", ".join(["?"] * len(CAMPOS_CONTADOR))
		con.execute(
			"INSERT INTO contadores (id, " + columnas + ") VALUES (1, " + marcas + ")",
			valores,
		)
		return
	asignaciones = ", ".join(campo + " = ?" for campo in CAMPOS_CONTADOR)
	con.execute(
		"UPDATE contadores SET " + asignaciones + " WHERE id = 1",
		valores,
	)


def escribir_archivo_contadores(path, snapshot):
	con = conectar_archivo(path)
	try:
		con.execute("BEGIN IMMEDIATE")
		escribir_fila_contadores(con, snapshot)
		con.execute("COMMIT")
	except Exception:
		try:
			con.execute("ROLLBACK")
		except sqlite3.Error:
			pass
		raise
	finally:
		con.close()


def guardar_en(path, snapshot, recuperar):
	try:
		escribir_archivo_contadores(path, snapshot)
	except sqlite3.Error as error:
		if not (recuperar and base_corrupta(error)):
			raise
		apartar_base(path)
		escribir_archivo_contadores(path, snapshot)


def guardar_contadores(snapshot):
	guardar_en(CONTADORES_PATH, snapshot, True)
	if os.path.abspath(DB_PATH) == os.path.abspath(CONTADORES_PATH):
		return
	try:
		guardar_en(DB_PATH, snapshot, False)
	except Exception as error:
		print("No se pudo respaldar el contador en la base anterior", error)


def leer_valores_iniciales():
	vivos = leer_tabla_contadores(CONTADORES_PATH)
	if vivos is LECTURA_OCUPADA:
		raise sqlite3.OperationalError("contadores ocupados")
	if vivos is not None:
		return vivos
	if os.path.abspath(DB_PATH) != os.path.abspath(CONTADORES_PATH):
		previos = leer_tabla_contadores(DB_PATH)
		if previos is LECTURA_OCUPADA:
			raise sqlite3.OperationalError("contadores ocupados")
		if previos is not None:
			print("Contadores recuperados desde la base anterior")
			return previos
	texto = leer_txt_contadores()
	if texto is not None:
		print("Contadores recuperados desde el archivo anterior")
		return texto
	return {campo: 0 for campo in CAMPOS_CONTADOR}


def leer_txt_contadores():
	valores = {campo: 0 for campo in CAMPOS_CONTADOR}
	encontrado = False
	pares = (
		(ENTRADAS_PE, (
			"GeneralEntradasPe", "GeneralSalidasPe",
			"GeneralEntradasPe_Predio", "GeneralSalidasPe_Predio",
		)),
		(ENTRADAS_PS, (
			"GeneralEntradasPs", "GeneralSalidasPs",
			"GeneralEntradasPs_Predio", "GeneralSalidasPs_Predio",
		)),
	)
	for path, campos in pares:
		try:
			with open(path, "r", errors="replace") as handle:
				texto = handle.read()
		except OSError:
			continue
		for campo in campos:
			label = campo + ": "
			try:
				start = texto.index(label) + len(label)
				end = texto.index("$$", start)
				valores[campo] = int(texto[start:end].strip())
				encontrado = True
			except (ValueError, IndexError):
				continue
	if not encontrado:
		return None
	return valores


def asegurar_contadores():
	global contadores_cargados, contadores_generacion
	with carga_lock:
		if contadores_cargados:
			return
		try:
			valores = leer_valores_iniciales()
		except sqlite3.OperationalError as error:
			print("Contadores ocupados, se reintenta sin borrar el total", error)
			aviso_contadores.set()
			return
		except Exception as error:
			print("No se pudieron leer los contadores", error)
			aviso_contadores.set()
			return
		with contador_lock:
			if contadores_cargados:
				return
			for campo in CAMPOS_CONTADOR:
				contadores_mem[campo] = int(valores.get(campo, 0)) + int(contadores_pendientes.get(campo, 0))
				contadores_pendientes[campo] = 0
			contadores_cargados = True
			contadores_generacion += 1
			snapshot = dict(contadores_mem)
		try:
			guardar_contadores(snapshot)
		except Exception as error:
			print("No se pudo guardar el contador", error)
			aviso_contadores.set()
		with contador_lock:
			if sum(contadores_pendientes.values()) == 0:
				return
			for campo in CAMPOS_CONTADOR:
				contadores_mem[campo] += int(contadores_pendientes.get(campo, 0))
				contadores_pendientes[campo] = 0
			contadores_generacion += 1
			snapshot = dict(contadores_mem)
		try:
			guardar_contadores(snapshot)
		except Exception as error:
			print("No se pudo guardar el contador", error)
			aviso_contadores.set()


def preparar_contadores():
	asegurar_contadores()
	cargar_predio()


def persistir_contadores():
	with contador_lock:
		if not contadores_cargados:
			return
		snapshot = dict(contadores_mem)
		generacion = contadores_generacion
	guardar_contadores(snapshot)
	with contador_lock:
		if contadores_generacion != generacion:
			aviso_contadores.set()


def bucle_contadores():
	while True:
		aviso_contadores.wait(1)
		aviso_contadores.clear()
		try:
			if not contadores_cargados:
				asegurar_contadores()
			persistir_contadores()
		except Exception as error:
			print("No se pudo guardar el contador", error)
			aviso_contadores.set()
			sleep(0.5)


def incrementar_contador(normal, predio):
	global contadores_generacion
	campo = predio if en_predio() else normal
	if campo not in CAMPOS_CONTADOR:
		print("Contador desconocido " + str(campo))
		return
	if escritura_async:
		with contador_lock:
			if not contadores_cargados:
				contadores_pendientes[campo] += 1
			else:
				contadores_mem[campo] += 1
				contadores_generacion += 1
		aviso_contadores.set()
		return
	asegurar_contadores()
	with contador_lock:
		if not contadores_cargados:
			contadores_pendientes[campo] += 1
			snapshot = None
		else:
			contadores_mem[campo] += 1
			contadores_generacion += 1
			snapshot = dict(contadores_mem)
	if snapshot is None:
		aviso_contadores.set()
		try:
			asegurar_contadores()
		except Exception as error:
			print("No se pudieron cargar los contadores", error)
		return
	if escritura_async:
		aviso_contadores.set()
		return
	try:
		guardar_contadores(snapshot)
	except Exception as error:
		print("No se pudo guardar el contador", error)
		aviso_contadores.set()


def tiempo_ms():
	return time.monotonic() * 1000


def nuevo_estado_barra():
	estado = {"val_activa": False, "ultima_cuenta": None}
	for sensor in ("se", "ss", "val"):
		for sufijo in ("inicio", "fin", "prev_inicio", "prev_fin", "reanudo", "fin_antes", "candidato"):
			estado[sensor + "_" + sufijo] = None
	return estado


estado_pe = nuevo_estado_barra()
estado_ps = nuevo_estado_barra()


def limpiar_pulsos(estado):
	for sensor in ("se", "ss", "val"):
		for sufijo in ("inicio", "fin", "prev_inicio", "prev_fin", "reanudo", "fin_antes", "candidato"):
			estado[sensor + "_" + sufijo] = None
	estado["val_activa"] = False


def paso_completo(estado):
	return None not in (estado["se_inicio"], estado["se_fin"], estado["ss_inicio"], estado["ss_fin"])


def fin_direccion(estado):
	fines = [estado["se_fin"], estado["ss_fin"]]
	fines = [valor for valor in fines if valor is not None]
	if not fines:
		return None
	return max(fines)


def inicio_direccion(estado):
	if estado["se_inicio"] is None or estado["ss_inicio"] is None:
		return None
	return min(estado["se_inicio"], estado["ss_inicio"])


def pulsos_se_cruzan(estado):
	return estado["se_inicio"] < estado["ss_fin"] and estado["ss_inicio"] < estado["se_fin"]


def direccion_de(estado):
	if estado["se_inicio"] < estado["ss_inicio"] and estado["se_fin"] < estado["ss_fin"]:
		return "entrada"
	if estado["ss_inicio"] < estado["se_inicio"] and estado["ss_fin"] < estado["se_fin"]:
		return "salida"
	return None


def validacion_en_ventana(estado):
	if estado["val_inicio"] is None:
		return False
	inicio = inicio_direccion(estado)
	fin = fin_direccion(estado)
	if inicio is None or fin is None:
		return False
	if estado["val_inicio"] > fin + VENTANA_VALIDACION_MS:
		return False
	if estado["val_inicio"] < inicio - VENTANA_VALIDACION_MS:
		return False
	if estado["val_activa"]:
		return True
	if estado["val_fin"] is None:
		return False
	return estado["val_fin"] >= inicio - VENTANA_VALIDACION_MS


def evaluar_paso(estado, umbral, momento):
	if not paso_completo(estado):
		return None
	if not pulsos_se_cruzan(estado):
		return "fantasma"
	if estado["se_fin"] - estado["se_inicio"] <= umbral or estado["ss_fin"] - estado["ss_inicio"] <= umbral:
		return "fantasma"
	if direccion_de(estado) is None:
		return "fantasma"
	if not validacion_en_ventana(estado):
		fin = fin_direccion(estado)
		if fin is not None and momento - fin > VENTANA_VALIDACION_MS:
			return "tardia"
		return None
	inicio = inicio_direccion(estado)
	if estado["ultima_cuenta"] is not None and inicio - estado["ultima_cuenta"] < SEPARACION_PASAJEROS_MS:
		return "fantasma"
	return direccion_de(estado)


def cerrar_decision(estado, decision, momento):
	if decision in ("entrada", "salida"):
		duracion = estado["se_fin"] - estado["se_inicio"] if decision == "entrada" else estado["ss_fin"] - estado["ss_inicio"]
		fin = fin_direccion(estado)
		estado["ultima_cuenta"] = momento if fin is None else fin
		limpiar_pulsos(estado)
		return decision, duracion
	if decision == "tardia":
		fin = fin_direccion(estado)
		duracion = None if fin is None else momento - fin
		limpiar_pulsos(estado)
		return decision, duracion
	if decision == "fantasma":
		limpiar_pulsos(estado)
		return decision, None
	return None, None


def puente_abierto(estado, momento):
	for sensor in ("se", "ss"):
		if estado[sensor + "_candidato"] is not None:
			return True
		if estado[sensor + "_inicio"] is not None and estado[sensor + "_fin"] is None:
			return True
		fin = estado[sensor + "_fin"]
		if fin is not None and momento - fin < PUENTE_MS:
			return True
	return False


def cerrar_si_listo(estado, umbral, momento):
	if puente_abierto(estado, momento):
		return None, None
	decision = evaluar_paso(estado, umbral, momento)
	if decision is None:
		return None, None
	return cerrar_decision(estado, decision, momento)


def continuar_pulso(estado, sensor, momento):
	fin = estado[sensor + "_fin"]
	if fin is None or momento - fin > PUENTE_MS:
		return False
	estado[sensor + "_fin_antes"] = fin
	estado[sensor + "_fin"] = None
	estado[sensor + "_reanudo"] = momento
	estado[sensor + "_candidato"] = None
	if sensor == "val":
		estado["val_activa"] = True
	return True


def descartar_paso_viejo(estado, momento):
	fin = fin_direccion(estado)
	aviso = None
	duracion = None
	if paso_completo(estado) and not validacion_en_ventana(estado):
		if fin is not None and momento - fin > VENTANA_VALIDACION_MS:
			aviso = "tardia"
			duracion = momento - fin
		limpiar_pulsos(estado)
	elif fin is not None and momento - fin > VENTANA_VALIDACION_MS:
		limpiar_pulsos(estado)
	return aviso, duracion


def cerrar_o_descartar(estado, umbral, momento):
	listo = cerrar_si_listo(estado, umbral, momento)
	if listo[0] is not None:
		return listo
	return descartar_paso_viejo(estado, momento)


def registrar_evento(estado, sensor, flanco, momento, umbral):
	if flanco == "sube" and sensor != "val":
		if continuar_pulso(estado, sensor, momento):
			return None, None
		estado[sensor + "_candidato"] = momento
		return None, None
	if sensor == "val" and flanco == "sube":
		if continuar_pulso(estado, sensor, momento):
			return None, None
		fin = fin_direccion(estado)
		aviso = None
		duracion = None
		if paso_completo(estado) and not validacion_en_ventana(estado) and fin is not None and momento - fin > VENTANA_VALIDACION_MS:
			aviso = "tardia"
			duracion = momento - fin
			limpiar_pulsos(estado)
		elif fin is not None and momento - fin > VENTANA_VALIDACION_MS and not paso_completo(estado):
			limpiar_pulsos(estado)
		estado["val_prev_inicio"] = estado["val_inicio"]
		estado["val_prev_fin"] = estado["val_fin"]
		estado["val_inicio"] = momento
		estado["val_fin"] = None
		estado["val_activa"] = True
		estado["val_reanudo"] = None
		if aviso is not None:
			return aviso, duracion
		return cerrar_si_listo(estado, umbral, momento)
	if sensor != "val" and estado[sensor + "_candidato"] is not None and estado[sensor + "_reanudo"] is None:
		inicio = estado[sensor + "_candidato"]
		estado[sensor + "_candidato"] = None
		if momento - inicio <= RUIDO_MS:
			return None, None
		aviso, duracion = cerrar_o_descartar(estado, umbral, momento)
		estado[sensor + "_inicio"] = inicio
		estado[sensor + "_fin"] = momento
		decision = cerrar_si_listo(estado, umbral, momento)
		if decision[0] is not None:
			return decision
		return aviso, duracion
	if sensor == "val":
		if estado["val_inicio"] is None and not estado["val_activa"]:
			return None, None
		reanudo = estado["val_reanudo"]
		if reanudo is not None and momento - reanudo <= RUIDO_MS:
			estado["val_fin"] = estado["val_fin_antes"]
			estado["val_reanudo"] = None
			estado["val_activa"] = False
			return cerrar_si_listo(estado, umbral, momento)
		if reanudo is None and estado["val_inicio"] is not None and momento - estado["val_inicio"] <= RUIDO_MS:
			estado["val_inicio"] = estado["val_prev_inicio"]
			estado["val_fin"] = estado["val_prev_fin"]
			estado["val_activa"] = estado["val_inicio"] is not None and estado["val_fin"] is None
			return None, None
		estado["val_activa"] = False
		estado["val_fin"] = momento
		estado["val_reanudo"] = None
		return cerrar_si_listo(estado, umbral, momento)
	reanudo = estado[sensor + "_reanudo"]
	if reanudo is not None and momento - reanudo <= RUIDO_MS:
		estado[sensor + "_fin"] = estado[sensor + "_fin_antes"]
		estado[sensor + "_reanudo"] = None
		return cerrar_si_listo(estado, umbral, momento)
	if estado[sensor + "_inicio"] is None:
		return None, None
	estado[sensor + "_fin"] = momento
	estado[sensor + "_reanudo"] = None
	return cerrar_si_listo(estado, umbral, momento)


def nuevo_monitor(momento):
	return {
		"inicio": momento,
		"nivel": {"se": 0, "ss": 0, "val": 0},
		"inicio_pulso": {"se": None, "ss": None, "val": None},
		"flancos": {"se": [], "ss": [], "val": []},
		"sanas": {"se": [], "ss": [], "val": []},
		"rapidas": [],
		"entradas": 0,
		"salidas": 0,
		"ultima_marca": None,
		"ultimo_aviso": {},
		"paso_abierto": False,
		"paso_vistos": set(),
		"paso_ultimo": None,
		"paso_sano": False,
		"pasos": [],
	}


monitores = {
	"pe": nuevo_monitor(0),
	"ps": nuevo_monitor(0),
}


def ahora_cr():
	return datetime.datetime.now(ZONA_CR)


def hora_costa_rica():
	return ahora_cr().hour


def en_silencio(hora=None):
	if hora is None:
		hora = hora_costa_rica()
	return hora >= 19 or hora < 7


def leer_unidad(path=None):
	path = path or UNIDAD_FILE
	try:
		with open(path, "r") as handle:
			for line in handle:
				texto = line.strip()
				if texto:
					return texto
	except OSError:
		return ""
	return ""


def recortar_hasta(lista, momento, ventana):
	limite = momento - ventana
	inicio = 0
	total = len(lista)
	while inicio < total and lista[inicio] < limite:
		inicio += 1
	if inicio:
		del lista[:inicio]


def cerrar_paso_hasta(monitor, momento):
	if not monitor.get("paso_abierto"):
		return
	ultimo = monitor.get("paso_ultimo")
	if ultimo is None or momento - ultimo <= PUENTE_MS:
		return
	for sensor in monitor.get("paso_vistos", ()):
		if monitor["nivel"].get(sensor) == 1:
			return
	if monitor.get("paso_sano") and monitor.get("paso_vistos"):
		monitor.setdefault("pasos", []).append((ultimo, frozenset(monitor["paso_vistos"])))
	monitor["paso_abierto"] = False
	monitor["paso_vistos"] = set()
	monitor["paso_sano"] = False
	monitor["paso_ultimo"] = None


def observar_flanco(monitor, sensor, flanco, momento, umbral):
	cerrar_paso_hasta(monitor, momento)
	monitor["flancos"][sensor].append(momento)
	if not monitor.get("paso_abierto"):
		monitor["paso_abierto"] = True
		monitor["paso_vistos"] = set()
		monitor["paso_sano"] = False
	monitor["paso_vistos"].add(sensor)
	if monitor.get("paso_ultimo") is None or momento >= monitor["paso_ultimo"]:
		monitor["paso_ultimo"] = momento
	if flanco == "sube":
		monitor["nivel"][sensor] = 1
		monitor["inicio_pulso"][sensor] = momento
		return
	monitor["nivel"][sensor] = 0
	inicio = monitor["inicio_pulso"].get(sensor)
	monitor["inicio_pulso"][sensor] = None
	if inicio is None:
		return
	if sensor != "val" and RUIDO_MS < momento - inicio <= umbral:
		monitor["rapidas"].append(momento)
	elif momento - inicio > umbral:
		monitor["sanas"][sensor].append(momento)
		monitor["paso_sano"] = True


def anotar_marca(monitor, decision, momento=None):
	if decision == "entrada":
		monitor["entradas"] += 1
	elif decision == "salida":
		monitor["salidas"] += 1
	else:
		return
	if momento is None:
		momento = tiempo_ms()
	monitor["ultima_marca"] = momento


def puede_avisar(monitor, clave, momento):
	ultimo = monitor["ultimo_aviso"].get(clave)
	return ultimo is None or momento - ultimo >= COOLDOWN_AVISO_MS


def marcar_aviso(monitor, clave, momento):
	monitor["ultimo_aviso"][clave] = momento


def reiniciar_marcas(monitor):
	monitor["entradas"] = 0
	monitor["salidas"] = 0


def sensor_para_conteo(puerta, sensor, invertida):
	if puerta == "ps" and invertida and sensor in ("se", "ss"):
		return "ss" if sensor == "se" else "se"
	return sensor


def desequilibrio(entradas, salidas, puerta):
	if puerta == "pe":
		if salidas - entradas > DIFERENCIA_ENTRADA:
			return "salidas"
		return None
	total = entradas + salidas
	if total < MIN_MARCAS_DESBALANCE:
		return None
	if puerta == "ps" and entradas >= salidas * FACTOR_DESBALANCE:
		return "entradas"
	return None


def mensaje_inicio(unidad, hora, invertida):
	texto = "Bus %s: servicio gpio arranco %s" % (unidad or "sin unidad", hora)
	if invertida:
		texto += ". Puerta salida con señales invertidas"
	return texto


def texto_detectaron(sensores):
	nombres = [NOMBRE_SENSOR[sensor] for sensor in sensores]
	if len(nombres) == 1:
		return nombres[0] + " sí detecta el paso"
	return " y ".join(nombres) + " sí detectan el paso"


def mensaje_fijo(unidad, puerta, sensor, nivel, detectaron):
	return "Bus %s puerta %s: hay paso de personas y el sensor %s permanece en %s. %s." % (
		unidad,
		NOMBRE_PUERTA[puerta],
		NOMBRE_SENSOR[sensor],
		nivel,
		texto_detectaron(detectaron),
	)


def mensaje_rapidas(unidad, puerta, cantidad):
	minutos = VENTANA_SENSOR_MS // 60000
	return "Bus %s puerta %s: %s señales demasiado rapidas en los ultimos %s min. No entran como marca valida." % (
		unidad, NOMBRE_PUERTA[puerta], cantidad, minutos,
	)


def mensaje_invertir(unidad, entradas, salidas):
	return "Bus %s puerta salida: %s entradas y %s salidas. Se invierten las señales." % (
		unidad, entradas, salidas,
	)


def mensaje_sigue_invertida(unidad, entradas, salidas):
	return "Bus %s puerta salida invertida sigue desbalanceada: %s entradas y %s salidas." % (
		unidad, entradas, salidas,
	)


def mensaje_entrada_desbalance(unidad, entradas, salidas):
	return "Bus %s puerta entrada: %s entradas y %s salidas." % (unidad, entradas, salidas)


def mensaje_salida_desbalance(unidad, entradas, salidas):
	return "Bus %s puerta salida: %s entradas y %s salidas." % (unidad, entradas, salidas)


def recortar_pasos(monitor, momento):
	limite = momento - VENTANA_SENSOR_MS
	monitor["pasos"] = [paso for paso in monitor.get("pasos", []) if paso[0] >= limite]


def sin_marca_reciente(monitor, momento):
	ultima = monitor.get("ultima_marca")
	if ultima is None:
		return momento - monitor["inicio"] >= VENTANA_SENSOR_MS
	return momento - ultima >= VENTANA_SENSOR_MS


def sensores_muertos(monitor, momento):
	if not sin_marca_reciente(monitor, momento):
		return []
	pasos = monitor.get("pasos", [])
	muertos = []
	for sensor in SENSORES_BARRA:
		if monitor["sanas"][sensor]:
			continue
		otros = frozenset(item for item in SENSORES_BARRA if item != sensor)
		juntos = [paso for paso in pasos if paso[1] == otros]
		if len(juntos) < MIN_PASOS_SENSOR_MUERTO:
			continue
		if juntos[-1][0] - juntos[0][0] < SPAN_SENSOR_MUERTO_MS:
			continue
		muertos.append((sensor, [item for item in SENSORES_BARRA if item in otros]))
	return muertos


def nivel_sensor(monitor, sensor, niveles):
	if niveles and sensor in niveles and niveles[sensor] is not None:
		return int(niveles[sensor])
	return int(monitor["nivel"].get(sensor, 0))


def leer_niveles_barra(puerta):
	if wiringpi is None:
		return None
	try:
		return {
			sensor: 1 if wiringpi.digitalRead(pin) else 0
			for sensor, pin in PINES_BARRA[puerta].items()
		}
	except Exception:
		return None


def plan_revision(monitor, puerta, unidad, momento, estado, niveles=None):
	silencio = en_silencio()
	pendientes = []
	if momento - monitor["inicio"] >= VENTANA_SENSOR_MS:
		cerrar_paso_hasta(monitor, momento)
		recortar_pasos(monitor, momento)
		for sensor in SENSORES_BARRA:
			recortar_hasta(monitor["sanas"][sensor], momento, VENTANA_SENSOR_MS)
			recortar_hasta(monitor["flancos"][sensor], momento, VENTANA_SENSOR_MS)
		for sensor, detectaron in sensores_muertos(monitor, momento):
			clave = "fijo-" + sensor
			if silencio or not puede_avisar(monitor, clave, momento):
				continue
			marcar_aviso(monitor, clave, momento)
			nivel = nivel_sensor(monitor, sensor, niveles)
			pendientes.append((mensaje_fijo(unidad, puerta, sensor, nivel, detectaron), None))
		recortar_hasta(monitor["rapidas"], momento, VENTANA_SENSOR_MS)
		if len(monitor["rapidas"]) >= MIN_RAPIDAS_VENTANA and not silencio and puede_avisar(monitor, "rapidas", momento):
			marcar_aviso(monitor, "rapidas", momento)
			pendientes.append((mensaje_rapidas(unidad, puerta, len(monitor["rapidas"])), None))
	balance = desequilibrio(monitor["entradas"], monitor["salidas"], puerta)
	if balance is None:
		return pendientes
	if puerta == "ps" and estado is None and silencio:
		pendientes.append((None, "invertir"))
		return pendientes
	if silencio or not puede_avisar(monitor, "balance", momento):
		return pendientes
	marcar_aviso(monitor, "balance", momento)
	if puerta == "ps" and estado is None:
		pendientes.append((mensaje_invertir(unidad, monitor["entradas"], monitor["salidas"]), "invertir"))
	elif puerta == "ps" and estado != 1:
		pendientes.append((mensaje_salida_desbalance(unidad, monitor["entradas"], monitor["salidas"]), None))
	elif puerta == "ps":
		pendientes.append((mensaje_sigue_invertida(unidad, monitor["entradas"], monitor["salidas"]), None))
	else:
		pendientes.append((mensaje_entrada_desbalance(unidad, monitor["entradas"], monitor["salidas"]), None))
	return pendientes


def config_sos():
	config = dict(config_chatbot())
	config["database"] = SOS_DB_NAME
	return config


def conectar_mysql(database, conectar=None, importar=None, config=None, connect_timeout=5, read_timeout=8):
	importar = importar or _import_original
	if config is None:
		config = config_chatbot()
		config = dict(config)
		config["database"] = database
	if not config.get("user"):
		raise RuntimeError("Falta el usuario de MySQL en " + SOS_DB_FILE)
	if conectar is not None:
		return conectar(config)
	pymysql = importar("pymysql")
	return pymysql.connect(
		host=config["host"],
		port=int(config["port"]),
		user=config["user"],
		password=config["password"],
		database=config["database"],
		connect_timeout=connect_timeout,
		read_timeout=read_timeout,
		write_timeout=read_timeout,
		autocommit=True,
		charset="utf8mb4",
	)


def enviar_mensaje(mensaje, conectar=None, importar=None, config=None):
	try:
		if config is None:
			config = config_chatbot()
		conexion = conectar_mysql(CHATBOT_DB, conectar, importar, config)
	except ImportError:
		print(mensaje)
		return False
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
	finally:
		conexion.close()
	return True


def leer_estado_inversion(unidad, conectar=None, importar=None, config=None):
	config = config or config_sos()
	conexion = conectar_mysql(SOS_DB_NAME, conectar, importar, config)
	try:
		cursor = conexion.cursor()
		cursor.execute("SELECT Estado FROM busesinvertidos WHERE Bus = %s LIMIT 1", (unidad,))
		fila = cursor.fetchone()
		cerrar = getattr(cursor, "close", None)
		if cerrar:
			cerrar()
	finally:
		conexion.close()
	if not fila:
		return None
	return int(fila[0])


def insertar_inversion(unidad, conectar=None, importar=None, config=None):
	config = config or config_sos()
	conexion = conectar_mysql(SOS_DB_NAME, conectar, importar, config)
	try:
		cursor = conexion.cursor()
		cursor.execute(
			"INSERT INTO busesinvertidos (Bus, Estado) VALUES (%s, %s)",
			(unidad, 1),
		)
		confirmar = getattr(conexion, "commit", None)
		if confirmar:
			confirmar()
		cerrar = getattr(cursor, "close", None)
		if cerrar:
			cerrar()
	finally:
		conexion.close()


def asegurar_inversion(unidad, consultar, insertar):
	estado = consultar(unidad)
	if estado is None:
		insertar(unidad)
		return "nueva"
	if int(estado) == 1:
		return "activa"
	return "apagada"


def actualizar_inversion(consultar=None):
	global salida_invertida
	unidad = leer_unidad()
	if not unidad:
		return salida_invertida
	estado = (consultar or leer_estado_inversion)(unidad)
	with estado_lock:
		salida_invertida = estado == 1
	return salida_invertida


def anunciar_inicio(enviar=None):
	unidad = leer_unidad() or "sin unidad"
	mensaje = mensaje_inicio(unidad, ahora_cr().strftime("%Y-%m-%d %H:%M"), salida_invertida)
	print(mensaje)
	(enviar or enviar_mensaje)(mensaje)
	return mensaje


def revisar_monitores(momento=None, enviar=None, consultar=None, insertar=None):
	global salida_invertida
	momento = tiempo_ms() if momento is None else momento
	unidad = leer_unidad() or "sin unidad"
	estado = 1 if salida_invertida else 0
	if unidad != "sin unidad":
		try:
			estado = (consultar or leer_estado_inversion)(unidad)
		except Exception as error:
			print("No se pudo leer busesinvertidos", error)
			estado = 1 if salida_invertida else 0
		else:
			with estado_lock:
				salida_invertida = estado == 1
	with estado_lock:
		acciones = []
		for puerta in ("pe", "ps"):
			acciones.extend(plan_revision(
				monitores[puerta], puerta, unidad, momento, estado, leer_niveles_barra(puerta),
			))
	for mensaje, accion in acciones:
		if mensaje:
			print(mensaje)
			(enviar or enviar_mensaje)(mensaje)
		if accion != "invertir" or unidad == "sin unidad":
			continue
		try:
			resultado = asegurar_inversion(
				unidad,
				consultar or leer_estado_inversion,
				insertar or insertar_inversion,
			)
		except Exception as error:
			print("No se pudo guardar busesinvertidos", error)
			continue
		if resultado == "nueva":
			with estado_lock:
				salida_invertida = True
				reiniciar_marcas(monitores["ps"])
	return acciones


def vigilar_barras():
	while True:
		sleep(REVISION_BARRAS_S)
		try:
			revisar_monitores()
		except Exception as error:
			print("Error monitor barras", error)


def intentar_cierre(puerta, umbral, momento=None):
	estado = estado_pe if puerta == "pe" else estado_ps
	momento = tiempo_ms() if momento is None else momento
	with estado_lock:
		resultado = cerrar_si_listo(estado, umbral, momento)
		if puerta in monitores:
			anotar_marca(monitores[puerta], resultado[0], momento)
	publicar_marca(puerta, resultado)
	return resultado


def vigilar_cierres():
	while True:
		sleep(0.05)
		try:
			intentar_cierre("pe", time_volumen_pe)
			intentar_cierre("ps", time_volumen_ps)
		except Exception as error:
			print("Error cierre barras", error)


def evento_barra(estado, sensor, flanco, momento, umbral, puerta=None):
	with estado_lock:
		if puerta in monitores:
			observar_flanco(monitores[puerta], sensor, flanco, momento, umbral)
		cuenta = sensor_para_conteo(puerta, sensor, salida_invertida)
		resultado = registrar_evento(estado, cuenta, flanco, momento, umbral)
		if puerta in monitores:
			anotar_marca(monitores[puerta], resultado[0], momento)
		return resultado


def publicar_marca(puerta, resultado):
	decision, duracion = resultado
	if decision is None or decision == "fantasma":
		return
	texto = "" if duracion is None else str(int(round(duracion)))
	if decision == "tardia":
		print("Signal Val tardia " + texto)
		return
	try:
		if puerta == "pe" and decision == "entrada":
			incremeta_entrada_pe()
		elif puerta == "pe" and decision == "salida":
			incremeta_salidas_pe()
		elif puerta == "ps" and decision == "entrada":
			incremeta_entrada_ps()
		elif puerta == "ps" and decision == "salida":
			incremeta_salidas_ps()
	except Exception as error:
		print("No se pudo guardar la marca", error)
	if puerta == "pe" and decision == "entrada":
		print("Pe Ent detectada duracion en ms: " + texto)
	elif puerta == "pe" and decision == "salida":
		print("Pe Sal detectada duracion en ms: " + texto)
	elif puerta == "ps" and decision == "entrada":
		print("Ps Ent detectada duracion en ms: " + texto)
	elif puerta == "ps" and decision == "salida":
		print("Ps Sal detectada duracion en ms: " + texto)


def leer_sensor(pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar):
	while wiringpi.digitalRead(pin) == 0:
		sleep(0.01)
	inicio = tiempo_ms()
	al_ver()
	publicar_marca(puerta, evento_barra(estado, sensor, "sube", inicio, umbral, puerta))
	while wiringpi.digitalRead(pin) == 1:
		sleep(0.01)
	fin = tiempo_ms()
	al_soltar()
	publicar_marca(puerta, evento_barra(estado, sensor, "baja", fin, umbral, puerta))
	if evento is not None:
		evento.set()


def vigilar_sensor(funcion, pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar):
	while True:
		try:
			leer_sensor(pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar)
		except Exception as error:
			print("Error sensor", error)
		sleep(0.1)


def getval_se():
	global val_se

	def al_ver():
		global val_se
		val_se = 1

	def al_soltar():
		global val_se
		val_se = 1

	vigilar_sensor(getval_se, 11, estado_pe, "se", "pe", time_volumen_pe, evt_entradaspe, al_ver, al_soltar)


def getval_se_ps():
	global val_se_ps

	def al_ver():
		global val_se_ps
		val_se_ps = 1

	def al_soltar():
		global val_se_ps
		val_se_ps = 1

	vigilar_sensor(getval_se_ps, 17, estado_ps, "se", "ps", time_volumen_ps, evt_entradasps, al_ver, al_soltar)


def getval_ss():
	global val_ss

	def al_ver():
		global val_ss
		val_ss = 1

	def al_soltar():
		global val_ss
		val_ss = 1

	vigilar_sensor(getval_ss, 12, estado_pe, "ss", "pe", time_volumen_pe, evt_salidaspe, al_ver, al_soltar)


def getval_ss_ps():
	global val_ss_ps

	def al_ver():
		global val_ss_ps
		val_ss_ps = 1

	def al_soltar():
		global val_ss_ps
		val_ss_ps = 1

	vigilar_sensor(getval_ss_ps, 19, estado_ps, "ss", "ps", time_volumen_ps, evt_salidasps, al_ver, al_soltar)


def getval_sv():
	global pe_validada
	global val_sv

	def al_ver():
		global pe_validada, val_sv
		pe_validada = 1
		val_sv = 1

	def al_soltar():
		global val_sv
		val_sv = 1

	vigilar_sensor(getval_sv, 14, estado_pe, "val", "pe", time_volumen_pe, evt_validadorpe, al_ver, al_soltar)


def getval_sv_ps():
	global pe_validada_ps
	global val_sv_ps

	def al_ver():
		global pe_validada_ps, val_sv_ps
		pe_validada_ps = 1
		val_sv_ps = 1

	def al_soltar():
		global pe_validada_ps, val_sv_ps
		pe_validada_ps = 0
		val_sv_ps = 1

	vigilar_sensor(getval_sv_ps, 20, estado_ps, "val", "ps", time_volumen_ps, evt_validadorps, al_ver, al_soltar)


def getval_bloqueo_pe():
	global pe_bloqueada
	global val_pe_bloqueo
	global time_off_pe_bloqueo
	global time_on_pe_bloqueo
	global time_duracion_pe_bloqueo
	time_off_pe_bloqueo=datetime.datetime.now()
	while wiringpi.digitalRead(11) == 0 and wiringpi.digitalRead(12)  and wiringpi.digitalRead(14) == 0 :
		sleep(0.05)		
		pe_bloqueada=0
	time_off_pe_bloqueo=datetime.datetime.now()
	
	pe_bloqueada=1
	while wiringpi.digitalRead(11) == 1 or wiringpi.digitalRead(12) == 1 or wiringpi.digitalRead(14) == 1 :
		sleep(0.05)
		val_sv=1
		time_on_pe_bloqueo=datetime.datetime.now()
		time_duracion_bloqueo=(time_on_pe_bloqueo-time_off_pe_bloqueo).total_seconds() * 1000
		if (time_duracion_bloqueo>3000):
			print("Barra bloqueada")
			sleep(1)
	pe_bloqueada=0
	val_pe_bloqueo=1;
	evt_bloqueope.set()
	threading.Timer(0.1,getval_bloqueo_pe).start()

def getval_bloqueo_ps():
	global ps_bloqueada
	global val_ps_bloqueo
	global time_off_ps_bloqueo
	global time_on_ps_bloqueo
	global time_duracion_ps_bloqueo
	time_off_ps_bloqueo=datetime.datetime.now()
	while wiringpi.digitalRead(17) == 0 and wiringpi.digitalRead(19)  and wiringpi.digitalRead(20) == 0 :
		sleep(0.05)		
		ps_bloqueada=0
	time_off_ps_bloqueo=datetime.datetime.now()
	
	ps_bloqueada=1
	while wiringpi.digitalRead(17) == 1 or wiringpi.digitalRead(19) == 1 or wiringpi.digitalRead(20) == 1 :
		sleep(0.05)
		val_sv_ps=1
		time_on_ps_bloqueo=datetime.datetime.now()
		time_duracion_bloqueo_ps=(time_on_ps_bloqueo-time_off_ps_bloqueo).total_seconds() * 1000
		if (time_duracion_bloqueo_ps>8000):
			print("Barra Salida bloqueada")
			sleep(1)
	ps_bloqueada=0
	val_ps_bloqueo=1;
	evt_bloqueops.set()
	threading.Timer(0.1,getval_bloqueo_ps).start()


def incremeta_entrada_pe():
	incrementar_contador("GeneralEntradasPe", "GeneralEntradasPe_Predio")

def incremeta_entrada_ps():
	incrementar_contador("GeneralEntradasPs", "GeneralEntradasPs_Predio")


def incremeta_salidas_pe():
	incrementar_contador("GeneralSalidasPe", "GeneralSalidasPe_Predio")

def incremeta_salidas_ps():
	incrementar_contador("GeneralSalidasPs", "GeneralSalidasPs_Predio")


def iniciar():
	global escritura_async, wiringpi
	try:
		preparar_contadores()
	except Exception as error:
		print("No se pudieron preparar los contadores", error)
	escritura_async = True
	threading.Thread(target=bucle_contadores, daemon=True).start()
	threading.Thread(target=bucle_predio, daemon=True).start()
	import wiringpi as modulo
	from wiringpi import GPIO
	wiringpi = modulo
	wiringpi.wiringPiSetup()
	wiringpi.pinMode(17, GPIO.INPUT)
	wiringpi.pinMode(19, GPIO.INPUT)
	wiringpi.pinMode(20, GPIO.INPUT)
	wiringpi.pinMode(11, GPIO.INPUT)
	wiringpi.pinMode(12, GPIO.INPUT)
	wiringpi.pinMode(14, GPIO.INPUT)
	ahora = tiempo_ms()
	monitores["pe"] = nuevo_monitor(ahora)
	monitores["ps"] = nuevo_monitor(ahora)
	global evt_entradaspe, evt_salidaspe, evt_validadorpe, evt_bloqueope
	global evt_entradasps, evt_salidasps, evt_validadorps, evt_bloqueops
	global val_se, val_ss, val_sv, val_pe_bloqueo
	global val_se_ps, val_ss_ps, val_sv_ps, val_ps_bloqueo
	evt_entradaspe=threading.Event()
	val_se=""
	threading.Thread(target=getval_se).start()
	evt_salidaspe=threading.Event()
	val_ss=""
	threading.Thread(target=getval_ss).start()
	evt_validadorpe=threading.Event()
	val_sv=""
	threading.Thread(target=getval_sv).start()
	evt_bloqueope=threading.Event()
	val_pe_bloqueo=""
	threading.Thread(target=getval_bloqueo_pe).start()

	evt_entradasps=threading.Event()
	val_se_ps=""
	threading.Thread(target=getval_se_ps).start()
	evt_salidasps=threading.Event()
	val_ss_ps=""
	threading.Thread(target=getval_ss_ps).start()
	evt_validadorps=threading.Event()
	val_sv_ps=""
	threading.Thread(target=getval_sv_ps).start()
	evt_bloqueops=threading.Event()
	val_ps_bloqueo=""
	threading.Thread(target=getval_bloqueo_ps).start()
	threading.Thread(target=vigilar_barras).start()
	threading.Thread(target=vigilar_cierres).start()
	try:
		actualizar_inversion()
	except Exception as error:
		print("No se pudo leer busesinvertidos", error)
	try:
		anunciar_inicio()
	except Exception as error:
		print("No se pudo avisar el arranque", error)


if __name__ == "__main__":
	iniciar()
