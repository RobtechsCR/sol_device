import os
import sqlite3
import tempfile
import time
import unittest
from decimal import Decimal

import gpio
import sql
import webservice


class PredioTest(unittest.TestCase):
	def setUp(self):
		self.directory = tempfile.mkdtemp()
		self.original = {}
		for module, names in (
			(gpio, ("ENTRADAS_PE", "ENTRADAS_PS", "PREDIO_FILE", "DB_PATH", "CONTADORES_PATH", "GPS_FILE")),
			(webservice, (
				"ENTRADAS_PE", "ENTRADAS_PS", "PREDIO_FILE", "GPS_FILE", "KM_FILE",
				"DEVICE_ID_PATH", "DB_CONFIG_FILE", "DB_PATH", "CONTADORES_PATH",
			)),
			(sql, (
				"BASE_DIR", "DB_PATH", "CONTADORES_PATH", "ENTRADAS_PE", "ENTRADAS_PS", "GPS_FILE",
				"SERVER_STATUS", "DEVICE_ID_PATH",
			)),
		):
			for name in names:
				self.original[(module, name)] = getattr(module, name)
		gpio.ENTRADAS_PE = os.path.join(self.directory, "pe.txt")
		gpio.ENTRADAS_PS = os.path.join(self.directory, "ps.txt")
		gpio.PREDIO_FILE = os.path.join(self.directory, "en_predio.txt")
		gpio.DB_PATH = os.path.join(self.directory, "backup.db")
		gpio.CONTADORES_PATH = os.path.join(self.directory, "contadores.db")
		gpio.GPS_FILE = os.path.join(self.directory, "gps_gpio.txt")
		gpio.reiniciar_conteo()
		webservice.ENTRADAS_PE = gpio.ENTRADAS_PE
		webservice.ENTRADAS_PS = gpio.ENTRADAS_PS
		webservice.PREDIO_FILE = gpio.PREDIO_FILE
		webservice.DB_PATH = gpio.DB_PATH
		webservice.CONTADORES_PATH = gpio.CONTADORES_PATH
		webservice.GPS_FILE = os.path.join(self.directory, "gps.txt")
		webservice.KM_FILE = os.path.join(self.directory, "km.txt")
		webservice.DEVICE_ID_PATH = os.path.join(self.directory, "device_id.txt")
		webservice.DB_CONFIG_FILE = os.path.join(self.directory, "sos_db.txt")
		sql.BASE_DIR = self.directory
		sql.DB_PATH = gpio.DB_PATH
		sql.CONTADORES_PATH = gpio.CONTADORES_PATH
		sql.ENTRADAS_PE = gpio.ENTRADAS_PE
		sql.ENTRADAS_PS = gpio.ENTRADAS_PS
		sql.GPS_FILE = webservice.GPS_FILE
		sql.SERVER_STATUS = os.path.join(self.directory, "serverstatus.txt")
		sql.DEVICE_ID_PATH = webservice.DEVICE_ID_PATH

	def tearDown(self):
		gpio.reiniciar_conteo()
		for (module, name), value in self.original.items():
			setattr(module, name, value)

	def gps_en(self, latitud, longitud, edad=0):
		self.escribir(
			gpio.GPS_FILE,
			"Latitud:%s,Longitud: %s,Velocidad: 0.05\nFix:%d" % (
				latitud, longitud, int(time.time()) - edad,
			),
		)

	def escribir(self, path, data):
		with open(path, "w") as handle:
			handle.write(data)

	def sembrar(self, **valores):
		base = {campo: 0 for campo in gpio.CAMPOS_CONTADOR}
		base.update(valores)
		gpio.guardar_contadores(base)
		gpio.contadores_cargados = False
		for campo in gpio.CAMPOS_CONTADOR:
			gpio.contadores_mem[campo] = 0
			gpio.contadores_pendientes[campo] = 0

	def test_la_transmision_sin_respuesta_se_confirma(self):
		params = (
			"2026-11-18 16:43:59", "9d623d49", "9.904499", "-84.127016", "0.071",
			"0", "0", "14", "85", 30092.5, "0", "0", "0", "0",
		)
		self.assertEqual(
			webservice.texto_transmision(params),
			"Transmision enviada 2026-11-18 16:43:59 9.904499,-84.127016 vel 0.071",
		)

	def test_cero_y_uno_del_servidor(self):
		for interpretar in (webservice.interpretar_predio, gpio.interpretar_predio):
			self.assertFalse(interpretar(0))
			self.assertTrue(interpretar(1))
			self.assertTrue(interpretar("1"))
			self.assertTrue(interpretar("1.0"))
			self.assertTrue(interpretar(Decimal("1.0")))
			self.assertTrue(interpretar(b"\x01"))
			self.assertFalse(interpretar(b"\x00"))
			self.assertFalse(interpretar(Decimal("0")))
			self.assertIsNone(interpretar(None))
			self.assertIsNone(interpretar("x"))

	def test_sin_coordenadas_no_cambia_el_estado(self):
		self.escribir(webservice.GPS_FILE, "Sin conexion con gps")
		self.escribir(webservice.PREDIO_FILE, "1\n")
		self.assertIsNone(webservice.coordenadas_actuales())
		webservice.actualizar_predio()
		with open(webservice.PREDIO_FILE, "r") as handle:
			self.assertEqual(handle.read().strip(), "1")

	def test_guarda_el_resultado_de_esEnPredio(self):
		self.escribir(webservice.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 0\nFix:%d" % int(time.time()))
		llamadas = []

		def consultar():
			llamadas.append(webservice.coordenadas_actuales())
			return True

		original = webservice.consultar_predio
		webservice.consultar_predio = consultar
		try:
			webservice.actualizar_predio()
		finally:
			webservice.consultar_predio = original
		self.assertEqual(llamadas, [("9.93", "-84.08")])
		self.assertFalse(os.path.exists(webservice.PREDIO_FILE))
		con = sqlite3.connect(webservice.CONTADORES_PATH)
		fila = con.execute("SELECT activo, lat, lon FROM predio WHERE id = 1").fetchone()
		con.close()
		self.assertEqual(fila[0], 1)
		self.assertAlmostEqual(fila[1], 9.93)
		self.assertAlmostEqual(fila[2], -84.08)
		self.escribir(gpio.PREDIO_FILE, "0\n")
		gpio.reiniciar_conteo()
		self.assertTrue(gpio.cargar_predio())
		self.assertTrue(gpio.en_predio())

	def test_fuera_de_predio_sigue_el_contador_actual(self):
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 99$$GeneralSalidasPe: 99$$")
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 5)
		self.assertEqual(webservice.get_salidas_pe(), 2)
		self.assertEqual(webservice.get_entradas_pe_predio(), 0)
		self.assertEqual(webservice.get_salidas_pe_predio(), 0)
		with open(gpio.ENTRADAS_PE, "r") as handle:
			self.assertIn("GeneralEntradasPe: 99$$", handle.read())

	def test_en_predio_cuenta_aparte_y_conserva_el_anterior(self):
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		gpio.aplicar_predio(True)
		gpio.incremeta_entrada_pe()
		gpio.incremeta_salidas_ps()
		self.assertEqual(webservice.get_entradas_pe(), 4)
		self.assertEqual(webservice.get_salidas_pe(), 2)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)
		self.assertEqual(webservice.get_salidas_ps(), 0)
		self.assertEqual(webservice.get_salidas_ps_predio(), 1)
		self.escribir(gpio.PREDIO_FILE, "1\n")
		gpio.aplicar_predio(False)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 5)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)

	def test_la_transmision_v5_lleva_los_ocho_contadores(self):
		self.assertEqual(webservice.CALL_TRANSMISION.count("%s"), 14)
		self.assertIn("insertarTranmision_v5", webservice.CALL_TRANSMISION)
		self.assertEqual(webservice.SQL_PREDIO, "SELECT esEnPredio(%s, %s)")
		self.escribir(webservice.DEVICE_ID_PATH, "abc12345")
		self.escribir(webservice.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 12.5")
		self.escribir(webservice.KM_FILE, "3.5")
		self.sembrar(
			GeneralEntradasPe=4, GeneralSalidasPe=2,
			GeneralEntradasPs=6, GeneralSalidasPs=1,
			GeneralEntradasPe_Predio=8, GeneralSalidasPe_Predio=7,
			GeneralEntradasPs_Predio=3, GeneralSalidasPs_Predio=9,
		)
		params = webservice.parametros_transmision()
		self.assertEqual(len(params), 14)
		self.assertEqual(params[1], "abc12345")
		self.assertEqual(params[2], "9.93")
		self.assertEqual(params[3], "-84.08")
		self.assertEqual(params[4], "12.5")
		self.assertEqual(params[5:9], ("4", "2", "6", "1"))
		self.assertEqual(params[9], 3.5)
		self.assertEqual(params[10:], ("8", "7", "3", "9"))

	def test_el_respaldo_local_agrega_los_contadores_de_predio(self):
		con = sqlite3.connect(sql.DB_PATH)
		con.execute(
			"""CREATE TABLE monitoreo(
				Fecha DATETIME not null,
				DeviceId VARCHAR(50) not null,
				latitud FLOAT not null,
				longitud FLOAT not null,
				Velocidad FLOAT not null,
				GeneralEntradasPe INTEGER not null,
				GeneralSalidasPe INTEGER not null,
				GeneralEntradasPs INTEGER not null,
				GeneralSalidasPs INTEGER not null,
				SrvOnline VARCHAR(50) not null
			)"""
		)
		con.commit()
		con.close()
		sql.init_db()
		con = sqlite3.connect(sql.DB_PATH)
		columnas = [row[1] for row in con.execute("PRAGMA table_info(monitoreo)")]
		con.close()
		for nombre in sql.PREDIO_COLUMNS:
			self.assertIn(nombre, columnas)
		self.escribir(sql.DEVICE_ID_PATH, "abc12345")
		self.escribir(sql.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 0")
		self.escribir(sql.SERVER_STATUS, "estado True")
		self.sembrar(
			GeneralEntradasPe=4, GeneralSalidasPe=2,
			GeneralEntradasPs=6, GeneralSalidasPs=1,
			GeneralEntradasPe_Predio=8, GeneralSalidasPe_Predio=7,
			GeneralEntradasPs_Predio=3, GeneralSalidasPs_Predio=9,
		)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 0$$GeneralSalidasPe: 0$$")
		sql.save_data_sql()
		con = sqlite3.connect(sql.DB_PATH)
		fila = con.execute(
			"SELECT GeneralEntradasPe, GeneralEntradasPe_Predio, GeneralSalidasPs_Predio FROM monitoreo"
		).fetchone()
		con.close()
		self.assertEqual(fila, (4, 8, 9))

	def test_un_txt_danado_no_cambia_el_total_de_la_base(self):
		self.sembrar(
			GeneralEntradasPe=4, GeneralSalidasPe=2,
			GeneralEntradasPs=6, GeneralSalidasPs=1,
			GeneralEntradasPs_Predio=3, GeneralSalidasPs_Predio=9,
		)
		with open(gpio.ENTRADAS_PE, "wb") as handle:
			handle.write(bytes([0xB5, 0xC4, 0x05, 0x8C, 0xFF]))
		self.escribir(gpio.ENTRADAS_PS, "GeneralEntradasPs: 0$$GeneralSalidasPs: 0$$")
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 5)
		self.assertEqual(webservice.get_salidas_pe(), 2)
		self.assertEqual(webservice.get_entradas_ps(), 6)
		self.assertEqual(webservice.get_salidas_ps_predio(), 9)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 100$$GeneralSalidasPe: 100$$")
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 6)
		self.assertEqual(sql.get_entradas_ps(), 6)
		self.assertTrue(os.path.exists(gpio.ENTRADAS_PE))

	def test_un_txt_con_otro_numero_no_pisa_la_base(self):
		self.sembrar(GeneralEntradasPe=8, GeneralSalidasPe=3)
		with open(gpio.ENTRADAS_PE, "wb") as handle:
			handle.write(b"\xff\xfeGeneralEntradasPe: 42$$GeneralSalidasPe: 3$$\x00")
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 9)
		self.assertEqual(webservice.get_salidas_pe(), 3)

	def test_una_base_danada_continua_por_el_valor_anterior(self):
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		self.assertEqual(webservice.get_entradas_pe(), 4)
		with open(gpio.CONTADORES_PATH, "w") as handle:
			handle.write("esto no es sqlite")
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 0$$GeneralSalidasPe: 0$$")
		gpio.contadores_cargados = False
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 5)
		self.assertEqual(sql.get_entradas_pe(), 5)
		self.assertEqual(gpio.contadores_mem["GeneralEntradasPe"], 5)

	def test_sin_base_continua_por_el_archivo_anterior(self):
		self.escribir(
			gpio.ENTRADAS_PE,
			"GeneralEntradasPe: 50$$GeneralSalidasPe: 7$$"
			"GeneralEntradasPe_Predio: 1$$GeneralSalidasPe_Predio: 2$$",
		)
		self.escribir(
			gpio.ENTRADAS_PS,
			"GeneralEntradasPs: 3$$GeneralSalidasPs: 4$$"
			"GeneralEntradasPs_Predio: 5$$GeneralSalidasPs_Predio: 6$$",
		)
		self.assertEqual(webservice.get_entradas_pe(), 50)
		self.assertEqual(sql.get_salidas_ps(), 4)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 51)
		self.assertEqual(webservice.get_salidas_pe(), 7)
		self.assertEqual(webservice.get_salidas_ps_predio(), 6)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 0$$GeneralSalidasPe: 0$$")
		gpio.contadores_cargados = False
		for campo in gpio.CAMPOS_CONTADOR:
			gpio.contadores_mem[campo] = 0
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 52)
		self.assertEqual(webservice.get_salidas_pe(), 7)

	def test_el_sensor_no_espera_la_base(self):
		gpio.escritura_async = True
		gpio.contadores_cargados = False
		original = gpio.leer_tabla_contadores

		def prohibido(path):
			raise AssertionError("el sensor toco la base")

		gpio.leer_tabla_contadores = prohibido
		try:
			gpio.incremeta_entrada_pe()
			gpio.incremeta_salidas_pe()
		finally:
			gpio.leer_tabla_contadores = original
			gpio.escritura_async = False
		self.assertEqual(gpio.contadores_pendientes["GeneralEntradasPe"], 1)
		self.assertEqual(gpio.contadores_pendientes["GeneralSalidasPe"], 1)
		gpio.asegurar_contadores()
		self.assertEqual(gpio.contadores_mem["GeneralEntradasPe"], 1)
		self.assertEqual(gpio.contadores_mem["GeneralSalidasPe"], 1)
		self.assertEqual(sum(gpio.contadores_pendientes.values()), 0)

	def test_sin_txt_la_primera_marca_queda_en_uno(self):
		gpio.incremeta_salidas_ps()
		self.assertEqual(webservice.get_salidas_ps(), 1)
		self.assertEqual(webservice.get_entradas_ps(), 0)
		self.assertFalse(os.path.exists(gpio.ENTRADAS_PS))

	def test_el_respaldo_lee_la_base_cuando_la_fila_existe(self):
		self.escribir(sql.DEVICE_ID_PATH, "abc12345")
		self.escribir(sql.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 0")
		self.escribir(sql.SERVER_STATUS, "estado True")
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 0$$GeneralSalidasPe: 0$$")
		gpio.incremeta_entrada_pe()
		sql.init_db()
		sql.save_data_sql()
		con = sqlite3.connect(sql.DB_PATH)
		fila = con.execute("SELECT GeneralEntradasPe, GeneralSalidasPe FROM monitoreo").fetchone()
		con.close()
		self.assertEqual(fila, (5, 2))

	def test_no_transmite_sin_fix_reciente(self):
		self.escribir(webservice.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 12.5\nFix:%d" % (int(time.time()) - 7200))
		llamadas = []
		original = webservice.enviar_transmision
		webservice.enviar_transmision = lambda params: llamadas.append(params)
		try:
			webservice.send_data_srv()
		finally:
			webservice.enviar_transmision = original
		self.assertEqual(llamadas, [])

	def test_no_transmite_una_coordenada_fuera_de_costa_rica(self):
		self.escribir(webservice.GPS_FILE, "Latitud:20.0,Longitud: -84.08,Velocidad: 12.5\nFix:%d" % int(time.time()))
		llamadas = []
		original = webservice.enviar_transmision
		webservice.enviar_transmision = lambda params: llamadas.append(params)
		try:
			webservice.send_data_srv()
		finally:
			webservice.enviar_transmision = original
		self.assertEqual(llamadas, [])
		self.assertIsNone(webservice.coordenadas_actuales())

	def test_transmite_con_fix_reciente_en_costa_rica(self):
		self.escribir(webservice.DEVICE_ID_PATH, "abc12345")
		self.escribir(webservice.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 12.5\nFix:%d" % int(time.time()))
		self.escribir(webservice.KM_FILE, "3.5")
		llamadas = []
		originales = (webservice.getUnidad, webservice.enviar_transmision)
		webservice.getUnidad = lambda: "458"
		webservice.enviar_transmision = lambda params: llamadas.append(params)
		try:
			webservice.send_data_srv()
		finally:
			webservice.getUnidad, webservice.enviar_transmision = originales
		self.assertEqual(len(llamadas), 1)
		self.assertEqual(llamadas[0][2], "9.93")
		self.assertEqual(llamadas[0][3], "-84.08")
		self.assertEqual(llamadas[0][4], "12.5")

	def test_coordenada_en_predio_no_cuenta_en_carretera(self):
		self.escribir(gpio.PREDIO_FILE, "0\n")
		self.gps_en("9.93606", "-84.2225")
		self.sembrar(GeneralEntradasPe=63278, GeneralSalidasPe=23736)
		llamadas = []

		def consultar(latitud, longitud):
			llamadas.append((latitud, longitud))
			return Decimal("1.0")

		gpio.refrescar_predio(consultar=consultar)
		gpio.incremeta_entrada_pe()
		gpio.incremeta_salidas_pe()
		self.assertEqual(llamadas, [(float("9.93606"), float("-84.2225"))])
		self.assertEqual(webservice.get_entradas_pe(), 63278)
		self.assertEqual(webservice.get_salidas_pe(), 23736)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)
		self.assertEqual(webservice.get_salidas_pe_predio(), 1)
		self.escribir(gpio.PREDIO_FILE, "0\n")
		gpio.incremeta_entrada_ps()
		self.assertEqual(webservice.get_entradas_ps(), 0)
		self.assertEqual(webservice.get_entradas_ps_predio(), 1)

	def test_una_consulta_en_cero_sigue_en_carretera(self):
		self.escribir(gpio.PREDIO_FILE, "1\n")
		self.gps_en("9.93", "-84.08")
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		gpio.refrescar_predio(consultar=lambda latitud, longitud: False)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 5)
		self.assertEqual(webservice.get_entradas_pe_predio(), 0)

	def test_si_la_consulta_falla_y_sigue_dentro_cuenta_predio(self):
		self.gps_en("9.93606", "-84.2225")
		gpio.refrescar_predio(consultar=lambda latitud, longitud: b"\x01")
		self.assertTrue(gpio.en_predio())
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None)
		self.assertTrue(gpio.en_predio())
		self.sembrar(GeneralEntradasPe=4, GeneralSalidasPe=2)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 4)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)

	def test_sin_servidor_salir_del_predio_vuelve_a_carretera(self):
		ahora = 1700000000
		self.gps_en_momento("9.93606", "-84.2225", ahora)
		self.sembrar(GeneralEntradasPe=10, GeneralSalidasPe=2)
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None, ahora=ahora)
		self.gps_en_momento("9.93606", "-84.2225", ahora + 5)
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None, ahora=ahora + 5)
		self.assertEqual(gpio.predio_modo, "local")
		self.assertTrue(gpio.en_predio())
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)
		salida = ahora + 20
		self.gps_en_momento("9.93", "-84.08", salida)
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None, ahora=salida)
		self.assertFalse(gpio.en_predio())
		self.assertEqual(gpio.predio_modo, "local")
		gpio.incremeta_entrada_pe()
		gpio.incremeta_salidas_pe()
		self.assertEqual(webservice.get_entradas_pe(), 11)
		self.assertEqual(webservice.get_salidas_pe(), 3)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)
		self.assertEqual(webservice.get_salidas_pe_predio(), 0)

	def test_esEnPredio_recibe_latitud_y_longitud(self):
		vistos = []

		class Cursor:
			def execute(self, sql, params):
				vistos.append(params)

			def fetchone(self):
				return (b"\x01",)

		class Conexion:
			def cursor(self):
				return Cursor()

			def close(self):
				pass

		original = gpio.config_chatbot
		gpio.config_chatbot = lambda: {
			"host": "127.0.0.1", "port": 3306, "user": "prueba",
			"password": "prueba", "database": "sos",
		}
		try:
			estado = gpio.consultar_es_en_predio(9.93606, -84.2225, conectar=lambda config: Conexion())
		finally:
			gpio.config_chatbot = original
		self.assertTrue(estado)
		self.assertEqual(vistos, [(9.93606, -84.2225)])
		self.assertEqual(gpio.SQL_PREDIO, "SELECT esEnPredio(%s, %s)")

	def test_un_fallo_al_guardar_no_pierde_la_marca(self):
		self.sembrar(GeneralEntradasPe=10, GeneralSalidasPe=1)
		gpio.incremeta_entrada_pe()
		self.assertEqual(gpio.contadores_mem["GeneralEntradasPe"], 11)
		gpio.escritura_async = True
		original = gpio.guardar_contadores

		def falla(snapshot):
			raise sqlite3.OperationalError("database is locked")

		gpio.guardar_contadores = falla
		try:
			gpio.publicar_marca("pe", ("entrada", 120))
			self.assertEqual(gpio.contadores_mem["GeneralEntradasPe"], 12)
			with self.assertRaises(sqlite3.OperationalError):
				gpio.persistir_contadores()
		finally:
			gpio.guardar_contadores = original
			gpio.escritura_async = False
		gpio.persistir_contadores()
		self.assertEqual(webservice.get_entradas_pe(), 12)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 13)

	def test_la_base_anterior_gana_sobre_un_txt_en_cero(self):
		self.sembrar(GeneralEntradasPe=40, GeneralSalidasPe=3)
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 41)
		os.remove(gpio.CONTADORES_PATH)
		self.escribir(gpio.ENTRADAS_PE, "GeneralEntradasPe: 0$$GeneralSalidasPe: 0$$")
		gpio.contadores_cargados = False
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 42)
		self.assertEqual(gpio.contadores_mem["GeneralSalidasPe"], 3)

	def test_una_base_ocupada_no_reinicia_el_total(self):
		self.sembrar(GeneralEntradasPe=20, GeneralSalidasPe=4)
		gpio.contadores_cargados = False
		original = gpio.leer_tabla_contadores

		def ocupada(path):
			if os.path.abspath(path) == os.path.abspath(gpio.CONTADORES_PATH):
				return gpio.LECTURA_OCUPADA
			return original(path)

		gpio.leer_tabla_contadores = ocupada
		try:
			gpio.preparar_contadores()
			self.assertFalse(gpio.contadores_cargados)
			gpio.incremeta_entrada_pe()
			self.assertEqual(gpio.contadores_pendientes["GeneralEntradasPe"], 1)
			self.assertEqual(gpio.contadores_mem["GeneralEntradasPe"], 0)
		finally:
			gpio.leer_tabla_contadores = original
		gpio.preparar_contadores()
		self.assertEqual(webservice.get_entradas_pe(), 21)
		self.assertEqual(webservice.get_salidas_pe(), 4)

	def test_predio_brasil_se_reconoce_sin_servidor(self):
		self.assertTrue(gpio.es_en_predio_local(9.93606, -84.2225))
		self.assertTrue(webservice.es_en_predio_local(9.93606, -84.2225))
		self.assertTrue(gpio.es_en_predio_local(9.904579, -84.127502))
		self.assertFalse(gpio.es_en_predio_local(9.93, -84.08))
		self.assertFalse(webservice.es_en_predio_local(9.93, -84.08))
		self.assertEqual(gpio.PUNTOS_PREDIO, webservice.PUNTOS_PREDIO)

	def gps_en_momento(self, latitud, longitud, momento, velocidad="0.05"):
		self.escribir(
			gpio.GPS_FILE,
			"Latitud:%s,Longitud: %s,Velocidad: %s\nFix:%d" % (
				latitud, longitud, velocidad, int(momento),
			),
		)

	def test_sin_servidor_el_predio_local_sigue_cada_5_segundos(self):
		ahora = 1700000000
		self.gps_en_momento("9.93606", "-84.2225", ahora)
		self.sembrar(GeneralEntradasPe=10, GeneralSalidasPe=2)
		llamadas = []

		def consultar(latitud, longitud):
			llamadas.append((latitud, longitud))
			return None

		gpio.refrescar_predio(consultar=consultar, ahora=ahora)
		self.assertEqual(len(llamadas), 1)
		self.assertEqual(gpio.predio_modo, "local")
		self.assertTrue(gpio.en_predio())
		self.gps_en_momento("9.93606", "-84.2225", ahora + 4)
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 4)
		self.assertEqual(len(llamadas), 1)
		self.gps_en_momento("9.93606", "-84.2225", ahora + 5)
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 5)
		self.assertEqual(len(llamadas), 1)
		self.assertTrue(gpio.en_predio())
		gpio.incremeta_entrada_pe()
		self.assertEqual(webservice.get_entradas_pe(), 10)
		self.assertEqual(webservice.get_entradas_pe_predio(), 1)
		recuperacion = ahora + 15 * 60
		self.gps_en_momento("9.93606", "-84.2225", recuperacion)
		gpio.refrescar_predio(consultar=consultar, ahora=recuperacion)
		self.assertEqual(len(llamadas), 2)
		self.assertEqual(gpio.predio_modo, "local")

	def test_en_movimiento_el_servidor_se_consulta_cada_15_segundos(self):
		ahora = 1700000000
		self.gps_en_momento("9.93", "-84.08", ahora, "25")
		llamadas = []

		def consultar(latitud, longitud):
			llamadas.append(ahora if not llamadas else None)
			return False

		gpio.refrescar_predio(consultar=consultar, ahora=ahora)
		self.gps_en_momento("9.93", "-84.08", ahora + 14, "25")
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 14)
		self.assertEqual(len(llamadas), 1)
		self.assertEqual(gpio.predio_modo, "servidor")
		self.gps_en_momento("9.93", "-84.08", ahora + 15, "25")
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 15)
		self.assertEqual(len(llamadas), 2)

	def test_detenido_el_servidor_se_consulta_cada_60_segundos(self):
		ahora = 1700000000
		self.gps_en_momento("9.93", "-84.08", ahora, "10")
		llamadas = []

		def consultar(latitud, longitud):
			llamadas.append(1)
			return False

		gpio.refrescar_predio(consultar=consultar, ahora=ahora)
		self.gps_en_momento("9.93", "-84.08", ahora + 15, "10")
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 15)
		self.assertEqual(len(llamadas), 1)
		self.gps_en_momento("9.93", "-84.08", ahora + 60, "0")
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 60)
		self.assertEqual(len(llamadas), 2)
		self.assertEqual(gpio.predio_modo, "servidor")

	def test_al_acelerar_la_consulta_no_espera_el_minuto(self):
		ahora = 1700000000
		self.gps_en_momento("9.93", "-84.08", ahora, "0")
		llamadas = []

		def consultar(latitud, longitud):
			llamadas.append(1)
			return True

		gpio.refrescar_predio(consultar=consultar, ahora=ahora)
		self.gps_en_momento("9.93", "-84.08", ahora + 15, "11")
		gpio.refrescar_predio(consultar=consultar, ahora=ahora + 15)
		self.assertEqual(len(llamadas), 2)

	def test_un_dato_del_servidor_vuelve_al_ciclo_inicial(self):
		ahora = 1700000000
		self.gps_en_momento("9.93606", "-84.2225", ahora, "30")
		gpio.predio_modo = "local"
		gpio.predio_proximo_servidor = ahora
		gpio.refrescar_predio(consultar=lambda latitud, longitud: False, ahora=ahora)
		self.assertEqual(gpio.predio_modo, "servidor")
		self.assertFalse(gpio.en_predio())
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None, ahora=ahora + 1)
		self.assertEqual(gpio.predio_modo, "servidor")
		self.assertFalse(gpio.en_predio())
		self.gps_en_momento("9.93606", "-84.2225", ahora + 15, "30")
		gpio.refrescar_predio(consultar=lambda latitud, longitud: None, ahora=ahora + 15)
		self.assertEqual(gpio.predio_modo, "local")
		self.assertTrue(gpio.en_predio())

	def test_sin_servidor_el_webservice_guarda_el_predio_local(self):
		self.escribir(
			webservice.GPS_FILE,
			"Latitud:9.93606,Longitud: -84.2225,Velocidad: 0\nFix:%d" % int(time.time()),
		)
		original = webservice.consultar_predio
		def falla():
			raise RuntimeError("sin servidor")
		webservice.consultar_predio = falla
		try:
			webservice.actualizar_predio()
			con = sqlite3.connect(webservice.CONTADORES_PATH)
			fila = con.execute("SELECT activo FROM predio WHERE id = 1").fetchone()
			con.close()
			self.assertEqual(fila[0], 1)
			self.escribir(
				webservice.GPS_FILE,
				"Latitud:9.93,Longitud: -84.08,Velocidad: 30\nFix:%d" % int(time.time()),
			)
			webservice.actualizar_predio()
			con = sqlite3.connect(webservice.CONTADORES_PATH)
			fila = con.execute("SELECT activo FROM predio WHERE id = 1").fetchone()
			con.close()
			self.assertEqual(fila[0], 0)
		finally:
			webservice.consultar_predio = original

	def test_un_gps_viejo_no_se_lee_como_posicion_actual(self):
		self.escribir(sql.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 40\nFix:%d" % (int(time.time()) - 7200))
		self.assertEqual(sql.get_latitud(), 0.0)
		self.assertEqual(sql.get_longitud(), 0.0)
		self.escribir(sql.GPS_FILE, "Latitud:9.93,Longitud: -84.08,Velocidad: 40\nFix:%d" % int(time.time()))
		self.assertEqual(sql.get_latitud(), 9.93)
		self.assertEqual(sql.get_longitud(), -84.08)


if __name__ == "__main__":
	unittest.main()
