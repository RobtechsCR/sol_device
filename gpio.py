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
ENTRADAS_PE = os.path.join(BASE_DIR, "data_barras_entradas_pe.txt")
ENTRADAS_PS = os.path.join(BASE_DIR, "data_barras_entradas_ps.txt")
PREDIO_FILE = os.path.join(BASE_DIR, "en_predio.txt")
CAMPOS_PE = (
	"GeneralEntradasPe",
	"GeneralSalidasPe",
	"GeneralEntradasPe_Predio",
	"GeneralSalidasPe_Predio",
)
CAMPOS_PS = (
	"GeneralEntradasPs",
	"GeneralSalidasPs",
	"GeneralEntradasPs_Predio",
	"GeneralSalidasPs_Predio",
)
contador_lock = threading.Lock()
wiringpi = None
VENTANA_VALIDACION_MS = 2000
SEPARACION_PASAJEROS_MS = 500
estado_lock = threading.Lock()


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




def en_predio():
	try:
		with open(PREDIO_FILE, "r") as handle:
			return handle.read().strip() == "1"
	except OSError:
		return False


def leer_contadores(path, campos):
	try:
		with open(path, "r") as handle:
			filedata = handle.read()
	except OSError:
		filedata = ""
	valores = {}
	for campo in campos:
		label = campo + ": "
		try:
			start = filedata.index(label) + len(label)
			end = filedata.index("$$", start)
			valores[campo] = int(filedata[start:end].strip())
		except (ValueError, IndexError):
			valores[campo] = 0
	return valores


def escribir_contadores(path, campos, valores):
	body = "".join(campo + ": " + str(int(valores[campo])) + "$$" for campo in campos)
	atomic_write(path, body)


def incrementar_contador(path, campos, normal, predio):
	with contador_lock:
		valores = leer_contadores(path, campos)
		campo = predio if en_predio() else normal
		valores[campo] = int(valores.get(campo, 0)) + 1
		escribir_contadores(path, campos, valores)


def tiempo_ms():
	return time.monotonic() * 1000


def nuevo_estado_barra():
	return {
		"se_inicio": None,
		"se_fin": None,
		"ss_inicio": None,
		"ss_fin": None,
		"val_inicio": None,
		"val_fin": None,
		"val_activa": False,
		"ultima_cuenta": None,
	}


estado_pe = nuevo_estado_barra()
estado_ps = nuevo_estado_barra()


def limpiar_pulsos(estado):
	for clave in ("se_inicio", "se_fin", "ss_inicio", "ss_fin", "val_inicio", "val_fin"):
		estado[clave] = None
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
		estado["ultima_cuenta"] = momento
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


def registrar_evento(estado, sensor, flanco, momento, umbral):
	if flanco == "sube" and sensor != "val":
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
		estado[sensor + "_inicio"] = momento
		estado[sensor + "_fin"] = None
		return aviso, duracion
	if sensor == "val" and flanco == "sube":
		fin = fin_direccion(estado)
		aviso = None
		duracion = None
		if paso_completo(estado) and not validacion_en_ventana(estado) and fin is not None and momento - fin > VENTANA_VALIDACION_MS:
			aviso = "tardia"
			duracion = momento - fin
			limpiar_pulsos(estado)
		elif fin is not None and momento - fin > VENTANA_VALIDACION_MS and not paso_completo(estado):
			limpiar_pulsos(estado)
		estado["val_inicio"] = momento
		estado["val_fin"] = None
		estado["val_activa"] = True
		decision = evaluar_paso(estado, umbral, momento)
		if decision is None:
			return aviso, duracion
		return cerrar_decision(estado, decision, momento)
	if sensor == "val" and flanco == "baja":
		if estado["val_inicio"] is None and not estado["val_activa"]:
			return None, None
		estado["val_activa"] = False
		estado["val_fin"] = momento
	else:
		if estado[sensor + "_inicio"] is None:
			return None, None
		estado[sensor + "_fin"] = momento
	decision = evaluar_paso(estado, umbral, momento)
	if decision is None:
		return None, None
	return cerrar_decision(estado, decision, momento)


def evento_barra(estado, sensor, flanco, momento, umbral):
	with estado_lock:
		return registrar_evento(estado, sensor, flanco, momento, umbral)


def publicar_marca(puerta, resultado):
	decision, duracion = resultado
	if decision is None or decision == "fantasma":
		return
	texto = "" if duracion is None else str(int(round(duracion)))
	if decision == "tardia":
		print("Signal Val tardia " + texto)
		return
	if puerta == "pe" and decision == "entrada":
		incremeta_entrada_pe()
		print("Pe Ent detectada duracion en ms: " + texto)
	elif puerta == "pe" and decision == "salida":
		incremeta_salidas_pe()
		print("Pe Sal detectada duracion en ms: " + texto)
	elif puerta == "ps" and decision == "entrada":
		incremeta_entrada_ps()
		print("Ps Ent detectada duracion en ms: " + texto)
	elif puerta == "ps" and decision == "salida":
		incremeta_salidas_ps()
		print("Ps Sal detectada duracion en ms: " + texto)


def leer_sensor(pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar):
	while wiringpi.digitalRead(pin) == 0:
		sleep(0.01)
	inicio = tiempo_ms()
	al_ver()
	publicar_marca(puerta, evento_barra(estado, sensor, "sube", inicio, umbral))
	while wiringpi.digitalRead(pin) == 1:
		sleep(0.01)
	fin = tiempo_ms()
	al_soltar()
	publicar_marca(puerta, evento_barra(estado, sensor, "baja", fin, umbral))
	if evento is not None:
		evento.set()


def vigilar_sensor(funcion, pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar):
	try:
		leer_sensor(pin, estado, sensor, puerta, umbral, evento, al_ver, al_soltar)
	except Exception as error:
		print("Error sensor", error)
	threading.Timer(0.1, funcion).start()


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
	incrementar_contador(ENTRADAS_PE, CAMPOS_PE, "GeneralEntradasPe", "GeneralEntradasPe_Predio")

def incremeta_entrada_ps():
	incrementar_contador(ENTRADAS_PS, CAMPOS_PS, "GeneralEntradasPs", "GeneralEntradasPs_Predio")


def incremeta_salidas_pe():
	incrementar_contador(ENTRADAS_PE, CAMPOS_PE, "GeneralSalidasPe", "GeneralSalidasPe_Predio")

def incremeta_salidas_ps():
	incrementar_contador(ENTRADAS_PS, CAMPOS_PS, "GeneralSalidasPs", "GeneralSalidasPs_Predio")


def iniciar():
	global wiringpi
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


if __name__ == "__main__":
	iniciar()
