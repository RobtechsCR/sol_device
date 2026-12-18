import builtins
import importlib.util
import os
import subprocess
import sys
import time
import traceback

SCRIPT_NOMBRE = "webservice.py"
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
import os
import sqlite3
import subprocess
import time
import uuid

import pytz
import zeep

BASE_DIR = "/home/orangepi/Documents"
DEVICE_ID_PATH = os.path.join(BASE_DIR, "device_id.txt")
GPS_FILE = os.path.join(BASE_DIR, "gps.txt")
EDAD_FIX_RECIENTE = 60
LAT_MIN = 8.0
LAT_MAX = 11.25
LON_MIN = -85.98
LON_MAX = -82.50
KM_FILE = os.path.join(BASE_DIR, "km.txt")
SERVER_STATUS = os.path.join(BASE_DIR, "serverstatus.txt")
FECHA_FILE = os.path.join(BASE_DIR, "fecha_srv.txt")
UNIDAD_FILE = os.path.join(BASE_DIR, "unidad_srv.txt")
ENTRADAS_PE = os.path.join(BASE_DIR, "data_barras_entradas_pe.txt")
ENTRADAS_PS = os.path.join(BASE_DIR, "data_barras_entradas_ps.txt")
DB_PATH = os.path.join(BASE_DIR, "backup.db")
CONTADORES_PATH = os.path.join(BASE_DIR, "contadores.db")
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
PREDIO_FILE = os.path.join(BASE_DIR, "en_predio.txt")
DB_CONFIG_FILE = os.path.join(BASE_DIR, "sos_db.txt")
WSDL = "http://45.32.7.136:8080/WebServiceSOLV3-3/SolSrv?wsdl"
SOS_DB_HOST = "45.32.7.136"
SOS_DB_PORT = 3306
SOS_DB_NAME = "sos"
SQL_PREDIO = "SELECT esEnPredio(%s, %s)"
PUNTOS_PREDIO = (
	(9.904579, -84.127502, 30),
	(9.904741, -84.127053, 60),
	(9.904519, -84.126722, 50),
	(9.904179, -84.126238, 45),
	(9.936817, -84.222903, 100),
	(9.936501, -84.222180, 90),
)
CALL_TRANSMISION = (
	"CALL insertarTranmision_v5(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
timezone = pytz.timezone("America/Costa_Rica")

client = None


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




def get_client():
	global client
	if client is None:
		transport = zeep.Transport(timeout=5, operation_timeout=3)
		client = zeep.Client(wsdl=WSDL, transport=transport)
	return client


def reset_client():
	global client
	client = None


def device_id():
	try:
		if os.path.isfile(DEVICE_ID_PATH):
			with open(DEVICE_ID_PATH, "r") as handle:
				existing = handle.read().strip()
			if existing:
				return existing
		os.makedirs(BASE_DIR, exist_ok=True)
		new_id = str(uuid.uuid4())[-8:]
		try:
			fd = os.open(DEVICE_ID_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
		except FileExistsError:
			with open(DEVICE_ID_PATH, "r") as handle:
				existing = handle.read().strip()
			if existing:
				return existing
			raise
		with os.fdopen(fd, "w") as handle:
			handle.write(new_id)
		return new_id
	except OSError as error:
		print("No se pudo leer el id del dispositivo", error)
		return "unknown"


def getFecha():
	result = get_client().service.getFechaSrv()
	atomic_write(FECHA_FILE, str(result))
	try:
		subprocess.run(["timedatectl", "set-timezone", "America/Costa_Rica"], check=True)
		subprocess.run(["date", "-s", str(result)], check=True)
		print("Fecha Actualizada Exitosamente")
		print(result)
	except (subprocess.CalledProcessError, OSError) as error:
		print(error)
	return str(result)


def server_alive():
	now = datetime.datetime.now(timezone)
	try:
		result = get_client().service.checkConnection()
		print(result)
		atomic_write(SERVER_STATUS, str(now) + " estado " + str(result) + "\n")
	except Exception:
		print("SIN CONEXION")
		reset_client()
		try:
			atomic_write(SERVER_STATUS, str(now) + " estado SIN CONEXION")
		except OSError as error:
			print(error)


def getKM():
	try:
		with open(KM_FILE, "r") as handle:
			filedata = handle.read().strip()
		if filedata:
			return filedata
	except OSError:
		pass
	return "0"


def getUnidad():
	filedata = device_id()
	result = get_client().service.getUnidad(str(filedata))
	atomic_write(UNIDAD_FILE, str(result))
	return str(result)


def base_corrupta(error):
	texto = str(error).lower()
	return "malformed" in texto or "not a database" in texto or "disk image" in texto


def leer_tabla_contadores(path):
	if not path or not os.path.isfile(path):
		return None
	try:
		con = sqlite3.connect(path, timeout=1)
		con.execute("PRAGMA busy_timeout=1000")
	except sqlite3.Error as error:
		if base_corrupta(error):
			return None
		raise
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
	finally:
		con.close()


def leer_contadores_db():
	ocupada = False
	vistos = []
	for path in (CONTADORES_PATH, DB_PATH):
		if path in vistos:
			continue
		vistos.append(path)
		try:
			valores = leer_tabla_contadores(path)
		except sqlite3.OperationalError:
			ocupada = True
			continue
		if valores is not None:
			return valores
	if ocupada:
		raise sqlite3.OperationalError("contadores ocupados")
	return leer_txt_contadores()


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


def leer_contador(campo):
	valores = leer_contadores_db()
	if valores is None:
		return 0
	return valores[campo]


def get_salidas_pe():
	return leer_contador("GeneralSalidasPe")


def get_salidas_ps():
	return leer_contador("GeneralSalidasPs")


def get_entradas_pe():
	return leer_contador("GeneralEntradasPe")


def get_entradas_ps():
	return leer_contador("GeneralEntradasPs")


def get_entradas_pe_predio():
	return leer_contador("GeneralEntradasPe_Predio")


def get_salidas_pe_predio():
	return leer_contador("GeneralSalidasPe_Predio")


def get_entradas_ps_predio():
	return leer_contador("GeneralEntradasPs_Predio")


def get_salidas_ps_predio():
	return leer_contador("GeneralSalidasPs_Predio")


def parse_db_config(text):
	found = {}
	for line in str(text).splitlines():
		line = line.strip()
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, value = line.split("=", 1)
		key = key.strip().lower()
		if key in ("host", "port", "user", "password", "database"):
			found[key] = value.strip()
	if "port" in found and found["port"]:
		found["port"] = int(found["port"])
	return found


def db_config():
	asegurar_sos_db(DB_CONFIG_FILE)
	config = {
		"host": SOS_DB_HOST,
		"port": SOS_DB_PORT,
		"user": "",
		"password": "",
		"database": SOS_DB_NAME,
	}
	try:
		with open(DB_CONFIG_FILE, "r") as handle:
			config.update(parse_db_config(handle.read()))
	except OSError:
		pass
	return config


def connect_mysql(connect_timeout=5, read_timeout=8):
	import pymysql
	config = db_config()
	if not config.get("user"):
		raise RuntimeError("Falta el usuario de MySQL en " + DB_CONFIG_FILE)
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


def leer_gps():
	try:
		with open(GPS_FILE, "r") as handle:
			return handle.read()
	except OSError:
		return ""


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


def punto_util(texto, ahora=None):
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
	epoch = extraer_epoch(texto, "Fix:")
	ahora = time.time() if ahora is None else ahora
	if epoch is None or not (0 <= ahora - epoch <= EDAD_FIX_RECIENTE):
		return None
	if not en_costa_rica(latitud, longitud):
		return None
	return latitud, longitud


def coordenadas_actuales():
	if punto_util(leer_gps()) is None:
		return None
	return str(get_latitud()), str(get_longitud())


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


def consultar_predio():
	coords = coordenadas_actuales()
	if coords is None:
		return None
	connection = connect_mysql(connect_timeout=2, read_timeout=2)
	try:
		with connection.cursor() as cursor:
			cursor.execute(SQL_PREDIO, (float(coords[0]), float(coords[1])))
			row = cursor.fetchone()
	finally:
		connection.close()
	if not row:
		return None
	value = row[0] if not isinstance(row, dict) else next(iter(row.values()))
	return interpretar_predio(value)


CREATE_PREDIO = """
CREATE TABLE IF NOT EXISTS predio (
	id INTEGER PRIMARY KEY CHECK (id = 1),
	activo INTEGER NOT NULL,
	lat REAL,
	lon REAL,
	epoch REAL NOT NULL
)
"""


def guardar_estado_predio(activo, latitud, longitud, epoch):
	os.makedirs(os.path.dirname(CONTADORES_PATH) or ".", exist_ok=True)
	con = sqlite3.connect(CONTADORES_PATH, timeout=1, isolation_level=None)
	try:
		con.execute("PRAGMA busy_timeout=1000")
		con.execute(CREATE_PREDIO)
		con.execute(
			"INSERT INTO predio (id, activo, lat, lon, epoch) VALUES (1, ?, ?, ?, ?) "
			"ON CONFLICT(id) DO UPDATE SET activo = excluded.activo, lat = excluded.lat, "
			"lon = excluded.lon, epoch = excluded.epoch",
			(1 if activo else 0, latitud, longitud, epoch),
		)
	finally:
		con.close()


def predio_guardado():
	if not os.path.isfile(CONTADORES_PATH):
		return None
	try:
		con = sqlite3.connect(CONTADORES_PATH, timeout=1)
	except sqlite3.Error:
		return None
	try:
		existe = con.execute(
			"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'predio'"
		).fetchone()
		if not existe:
			return None
		fila = con.execute("SELECT activo FROM predio WHERE id = 1").fetchone()
	except sqlite3.Error:
		return None
	finally:
		con.close()
	if not fila:
		return None
	return int(fila[0]) == 1


def actualizar_predio():
	coords = coordenadas_actuales()
	if coords is None:
		return
	latitud = float(coords[0])
	longitud = float(coords[1])
	try:
		estado = consultar_predio()
	except Exception as error:
		print("No se pudo consultar el predio", error)
		estado = None
	if estado is None:
		estado = es_en_predio_local(latitud, longitud)
	anterior = predio_guardado()
	guardar_estado_predio(bool(estado), latitud, longitud, time.time())
	if anterior is None or anterior != bool(estado):
		print("En predio " + ("1" if estado else "0"))


def parametros_transmision():
	now = datetime.datetime.now(timezone).strftime("%Y-%m-%d %H:%M:%S")
	try:
		km = float(getKM())
	except (TypeError, ValueError):
		km = 0.0
	return (
		now,
		str(device_id()),
		str(get_latitud()),
		str(get_longitud()),
		str(get_velocidad()),
		str(get_entradas_pe()),
		str(get_salidas_pe()),
		str(get_entradas_ps()),
		str(get_salidas_ps()),
		km,
		str(get_entradas_pe_predio()),
		str(get_salidas_pe_predio()),
		str(get_entradas_ps_predio()),
		str(get_salidas_ps_predio()),
	)


def enviar_transmision(params):
	connection = connect_mysql()
	try:
		with connection.cursor() as cursor:
			cursor.execute(CALL_TRANSMISION, params)
			try:
				return cursor.fetchone()
			except Exception:
				return None
	finally:
		connection.close()


def get_latitud():
	try:
		with open(GPS_FILE, "r") as handle:
			filedata = handle.read()
		if "Latitud:" not in filedata:
			return "0"
		start = filedata.index("Latitud:") + 8
		end = filedata.index(",", start)
		return filedata[start:end].strip() or "0"
	except (OSError, ValueError):
		return "0"


def get_longitud():
	try:
		with open(GPS_FILE, "r") as handle:
			filedata = handle.read()
		if "Longitud: " not in filedata:
			return "0"
		start = filedata.index("Longitud: ") + 10
		end = filedata.index(",", start)
		return filedata[start:end].strip() or "0"
	except (OSError, ValueError):
		return "0"


def get_velocidad():
	try:
		with open(GPS_FILE, "r") as handle:
			filedata = handle.read()
		if "Velocidad: " not in filedata:
			return 0.0
		start = filedata.index("Velocidad: ") + 11
		token = filedata[start:].splitlines()[0].split(",")[0].strip()
		velocidad = float(token)
		print(velocidad)
		return velocidad
	except (OSError, ValueError):
		return 0.0


def texto_transmision(params):
	return "Transmision enviada " + str(params[0]) + " " + str(params[2]) + "," + str(params[3]) + " vel " + str(params[4])


def send_data_srv():
	if punto_util(leer_gps()) is None:
		print("Sin fix reciente, no se transmite")
		return
	try:
		print("Unidad Sol:" + getUnidad())
	except Exception as error:
		print(error)
		reset_client()
	try:
		params = parametros_transmision()
		enviar_transmision(params)
		print(texto_transmision(params))
	except Exception as error:
		print("No se pudo transmitir", error)


def main():
	print("Device Id:" + device_id())
	last_check = None
	last_send = None
	last_predio = None
	last_fecha_ok = None
	last_fecha_try = None
	while True:
		now = time.monotonic()
		fecha_pendiente = last_fecha_ok is None or now - last_fecha_ok >= 3600
		fecha_puede_reintentar = last_fecha_try is None or now - last_fecha_try >= 60
		if fecha_pendiente and fecha_puede_reintentar:
			last_fecha_try = now
			try:
				print("Fecha srv:" + getFecha())
				last_fecha_ok = time.monotonic()
			except Exception as error:
				print(error)
				reset_client()
		now = time.monotonic()
		if last_check is None or now - last_check >= 10:
			try:
				server_alive()
			except Exception as error:
				print(error)
				reset_client()
			last_check = time.monotonic()
		now = time.monotonic()
		if last_predio is None or now - last_predio >= 10:
			try:
				actualizar_predio()
			except Exception as error:
				print("No se pudo consultar el predio", error)
			last_predio = time.monotonic()
		now = time.monotonic()
		if last_send is None or now - last_send >= 15:
			send_data_srv()
			last_send = time.monotonic()
		time.sleep(1)


if __name__ == "__main__":
	main()
