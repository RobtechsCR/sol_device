import os
import tempfile
import unittest

import gpio


def pulsos(monitor, sensor, momento, umbral=80, cantidad=4, largo=None):
	largo = umbral + 40 if largo is None else largo
	for indice in range(cantidad):
		inicio = momento - 50000 + indice * 1000
		gpio.observar_flanco(monitor, sensor, "sube", inicio, umbral)
		gpio.observar_flanco(monitor, sensor, "baja", inicio + largo, umbral)


def eventos_pasos(sensores, momento, cantidad=4, umbral=80, largo=None):
	largo = umbral + 40 if largo is None else largo
	eventos = []
	for indice in range(cantidad):
		base = momento - 50000 + indice * 1000
		for sensor in sensores:
			eventos.append((base, sensor, "sube"))
			eventos.append((base + largo, sensor, "baja"))
	return eventos


def aplicar_eventos(monitor, eventos, umbral=80):
	for cuando, sensor, flanco in sorted(eventos):
		gpio.observar_flanco(monitor, sensor, flanco, cuando, umbral)


def pasos_conjunto(monitor, sensores, momento, cantidad=4, umbral=80):
	aplicar_eventos(monitor, eventos_pasos(sensores, momento, cantidad, umbral), umbral)


def pasos_sostenidos(monitor, sensores, momento, cantidad=None, umbral=80):
	cantidad = gpio.MIN_PASOS_SENSOR_MUERTO if cantidad is None else cantidad
	largo = umbral + 40
	ultima = momento - gpio.PUENTE_MS - 1
	primera = ultima - gpio.SPAN_SENSOR_MUERTO_MS
	for indice in range(cantidad):
		baja = primera if cantidad == 1 else primera + (ultima - primera) * indice // (cantidad - 1)
		for sensor in sensores:
			gpio.observar_flanco(monitor, sensor, "sube", baja - largo, umbral)
			gpio.observar_flanco(monitor, sensor, "baja", baja, umbral)


def monitor_con_dos_activos(callado, nivel=0):
	momento = gpio.VENTANA_SENSOR_MS
	monitor = gpio.nuevo_monitor(0)
	activos = [sensor for sensor in gpio.SENSORES_BARRA if sensor != callado]
	pasos_sostenidos(monitor, activos, momento)
	if nivel:
		monitor["nivel"][callado] = nivel
	return monitor, momento


class ConexionFalsa:
	def __init__(self, fila=None):
		self.fila = fila
		self.capturado = {}

	def cursor(self):
		return self

	def execute(self, sql, params):
		self.capturado["sql"] = sql
		self.capturado["params"] = params

	def fetchone(self):
		return self.fila

	def commit(self):
		pass

	def close(self):
		pass


class MonitorBarrasTest(unittest.TestCase):
	def setUp(self):
		self.invertida = gpio.salida_invertida
		self.unidad = gpio.UNIDAD_FILE
		self.hora = gpio.hora_costa_rica
		gpio.salida_invertida = False
		gpio.hora_costa_rica = lambda: 12
		gpio.monitores["pe"] = gpio.nuevo_monitor(0)
		gpio.monitores["ps"] = gpio.nuevo_monitor(0)

	def tearDown(self):
		gpio.salida_invertida = self.invertida
		gpio.UNIDAD_FILE = self.unidad
		gpio.hora_costa_rica = self.hora

	def test_un_sensor_fijo_en_cero_avisa_si_los_otros_trabajan(self):
		monitor, momento = monitor_con_dos_activos("val")
		avisos = gpio.plan_revision(monitor, "pe", "900", momento, 0)
		self.assertEqual(len(avisos), 1)
		self.assertIn("sensor VAL permanece en 0", avisos[0][0])
		self.assertIn("SE y SS sí detectan el paso", avisos[0][0])
		self.assertIsNone(avisos[0][1])

	def test_un_sensor_fijo_en_uno_avisa_el_nivel(self):
		monitor, momento = monitor_con_dos_activos("ss", nivel=1)
		avisos = gpio.plan_revision(monitor, "ps", "900", momento, 0)
		self.assertIn("sensor SS permanece en 1", avisos[0][0])
		self.assertIn("SE y VAL sí detectan el paso", avisos[0][0])

	def test_el_nivel_sale_del_pin_aunque_no_haya_flanco(self):
		monitor, momento = monitor_con_dos_activos("se")
		avisos = gpio.plan_revision(
			monitor, "ps", "458", momento, 0, {"se": 1, "ss": 0, "val": 0},
		)
		self.assertEqual(len(avisos), 1)
		self.assertIn("puerta salida: hay paso de personas y el sensor SE permanece en 1", avisos[0][0])
		self.assertIn("SS y VAL sí detectan el paso", avisos[0][0])

	def test_la_barra_vacia_no_avisa(self):
		monitor = gpio.nuevo_monitor(0)
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", gpio.VENTANA_SENSOR_MS, 0), [])

	def test_los_pulsos_separados_en_el_tiempo_no_avisan(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		eventos = eventos_pasos(["ss"], momento - 20000) + eventos_pasos(["val"], momento)
		aplicar_eventos(monitor, eventos)
		self.assertEqual(gpio.plan_revision(monitor, "ps", "458", momento, 0), [])

	def test_un_paso_completo_no_avisa(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		pasos_conjunto(monitor, gpio.SENSORES_BARRA, momento)
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", momento, 0), [])

	def test_un_solo_sensor_no_avisa_aunque_pulse_media_hora(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		pasos_sostenidos(monitor, ["val"], momento, cantidad=12)
		self.assertEqual(gpio.plan_revision(monitor, "ps", "452", momento, 0), [])

	def test_una_rafaga_de_un_minuto_no_avisa(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		for indice in range(12):
			base = momento - 60 * 1000 + indice * 4000
			for sensor in ("se", "val"):
				gpio.observar_flanco(monitor, sensor, "sube", base, 80)
				gpio.observar_flanco(monitor, sensor, "baja", base + 120, 80)
		self.assertEqual(gpio.plan_revision(monitor, "ps", "452", momento, 0), [])

	def test_una_marca_reciente_cancela_el_sensor_muerto(self):
		monitor, momento = monitor_con_dos_activos("ss")
		monitor["ultima_marca"] = momento - 5 * 60 * 1000
		self.assertEqual(gpio.plan_revision(monitor, "ps", "452", momento, 0), [])

	def test_cada_tipo_de_reporte_sale_una_vez_por_hora(self):
		monitor, momento = monitor_con_dos_activos("val")
		self.assertEqual(len(gpio.plan_revision(monitor, "pe", "900", momento, 0)), 1)
		siguiente = momento + 30 * 60 * 1000
		pasos_sostenidos(monitor, ["se", "ss"], siguiente)
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", siguiente, 0), [])
		otro = momento + gpio.COOLDOWN_AVISO_MS
		pasos_sostenidos(monitor, ["se", "ss"], otro)
		avisos = gpio.plan_revision(monitor, "pe", "900", otro, 0)
		self.assertEqual(len(avisos), 1)
		self.assertIn("sensor VAL permanece en 0", avisos[0][0])

	def test_las_tres_senales_activas_no_avisan(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		for sensor in gpio.SENSORES_BARRA:
			pulsos(monitor, sensor, momento)
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", momento, 0), [])

	def test_los_rebotes_del_paso_no_avisan_falla(self):
		momento = gpio.VENTANA_SENSOR_MS
		monitor = gpio.nuevo_monitor(0)
		pulsos(monitor, "se", momento, largo=10, cantidad=20)
		pulsos(monitor, "ss", momento, largo=25, cantidad=20)
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", momento, 0), [])

	def test_treinta_pulsos_rapidos_en_la_ventana_avisan_y_veintinueve_no(self):
		momento = gpio.VENTANA_SENSOR_MS
		pocos = gpio.nuevo_monitor(0)
		pulsos(pocos, "se", momento, largo=50, cantidad=29)
		self.assertEqual(gpio.plan_revision(pocos, "pe", "900", momento, 0), [])
		muchos = gpio.nuevo_monitor(0)
		pulsos(muchos, "se", momento, largo=50, cantidad=30)
		avisos = gpio.plan_revision(muchos, "pe", "900", momento, 0)
		self.assertEqual(len(avisos), 1)
		self.assertIn("30 señales demasiado rapidas en los ultimos 30 min", avisos[0][0])

	def test_las_senales_rapidas_fuera_de_los_30_min_no_cuentan(self):
		monitor = gpio.nuevo_monitor(0)
		momento = gpio.VENTANA_SENSOR_MS * 2
		pulsos(monitor, "se", momento - gpio.VENTANA_SENSOR_MS - 60 * 1000, largo=50, cantidad=40)
		pulsos(monitor, "se", momento, largo=50, cantidad=29)
		self.assertEqual(gpio.plan_revision(monitor, "ps", "445", momento, 0), [])
		self.assertEqual(len(monitor["rapidas"]), 29)

	def test_la_puerta_de_salida_se_invierte_si_entran_muchos_mas(self):
		monitor = gpio.nuevo_monitor(0)
		monitor["entradas"] = 30
		monitor["salidas"] = 2
		avisos = gpio.plan_revision(monitor, "ps", "900", 1000, None)
		self.assertEqual(avisos[0][1], "invertir")
		self.assertIn("Se invierten las señales", avisos[0][0])

	def test_la_puerta_de_salida_equilibrada_no_se_invierte(self):
		monitor = gpio.nuevo_monitor(0)
		monitor["entradas"] = 2
		monitor["salidas"] = 30
		self.assertEqual(gpio.plan_revision(monitor, "ps", "900", 1000, None), [])

	def test_la_inversion_apagada_no_se_vuelve_a_encender(self):
		monitor = gpio.nuevo_monitor(0)
		monitor["entradas"] = 30
		monitor["salidas"] = 2
		avisos = gpio.plan_revision(monitor, "ps", "900", 1000, 0)
		self.assertIsNone(avisos[0][1])
		self.assertNotIn("Se invierten", avisos[0][0])

	def test_la_puerta_de_entrada_avisa_si_la_diferencia_pasa_de_quince(self):
		normal = gpio.nuevo_monitor(0)
		normal["entradas"] = 40
		normal["salidas"] = 10
		self.assertEqual(gpio.plan_revision(normal, "pe", "900", 1000, None), [])
		justo = gpio.nuevo_monitor(0)
		justo["entradas"] = 20
		justo["salidas"] = 35
		self.assertEqual(gpio.plan_revision(justo, "pe", "900", 1000, None), [])
		aviso = gpio.nuevo_monitor(0)
		aviso["entradas"] = 14
		aviso["salidas"] = 30
		avisos = gpio.plan_revision(aviso, "pe", "900", 1000, None)
		self.assertIsNone(avisos[0][1])
		self.assertIn("puerta entrada: 14 entradas y 30 salidas", avisos[0][0])

	def test_el_estado_cero_no_inserta_de_nuevo(self):
		llamadas = []
		resultado = gpio.asegurar_inversion("900", lambda unidad: 0, llamadas.append)
		self.assertEqual(resultado, "apagada")
		self.assertEqual(llamadas, [])

	def test_sin_registro_inserta_el_bus(self):
		llamadas = []
		resultado = gpio.asegurar_inversion("900", lambda unidad: None, llamadas.append)
		self.assertEqual(resultado, "nueva")
		self.assertEqual(llamadas, ["900"])

	def test_la_revision_guarda_la_inversion_y_reinicia_el_conteo(self):
		directorio = tempfile.mkdtemp()
		ruta = os.path.join(directorio, "unidad_srv.txt")
		with open(ruta, "w") as handle:
			handle.write("900\n")
		gpio.UNIDAD_FILE = ruta
		gpio.monitores["ps"]["entradas"] = 30
		gpio.monitores["ps"]["salidas"] = 2
		estado = {"valor": None}
		insertados = []
		enviados = []

		def consultar(unidad):
			self.assertEqual(unidad, "900")
			return estado["valor"]

		def insertar(unidad):
			insertados.append(unidad)
			estado["valor"] = 1

		gpio.revisar_monitores(momento=5000, enviar=enviados.append, consultar=consultar, insertar=insertar)
		self.assertEqual(insertados, ["900"])
		self.assertTrue(gpio.salida_invertida)
		self.assertEqual(gpio.monitores["ps"]["entradas"], 0)
		self.assertTrue(any("Se invierten las señales" in texto for texto in enviados))

	def test_el_mensaje_usa_destino_y_estado_cero(self):
		conexion = ConexionFalsa()
		config = {"user": "u", "password": "p", "host": "h", "port": 3306, "database": "chatbot"}
		self.assertTrue(gpio.enviar_mensaje("Bus 900: servicio gpio arranco", conectar=lambda conf: conexion, config=config))
		self.assertIn("mensajes_automaticos", conexion.capturado["sql"])
		self.assertEqual(conexion.capturado["params"], ("50687465171", "Bus 900: servicio gpio arranco", 0, gpio.SISTEMA_AVISO))

	def test_la_inversion_se_guarda_en_sos(self):
		conexion = ConexionFalsa()
		config = {"user": "u", "password": "p", "host": "h", "port": 3306, "database": "sos"}
		gpio.insertar_inversion("900", conectar=lambda conf: conexion, config=config)
		self.assertIn("busesinvertidos", conexion.capturado["sql"])
		self.assertEqual(conexion.capturado["params"], ("900", 1))
		self.assertEqual(gpio.leer_estado_inversion("900", conectar=lambda conf: ConexionFalsa((1,)), config=config), 1)
		self.assertIsNone(gpio.leer_estado_inversion("900", conectar=lambda conf: ConexionFalsa(None), config=config))

	def test_el_arranque_nombra_el_bus(self):
		directorio = tempfile.mkdtemp()
		ruta = os.path.join(directorio, "unidad_srv.txt")
		with open(ruta, "w") as handle:
			handle.write("900\n")
		gpio.UNIDAD_FILE = ruta
		enviados = []
		texto = gpio.anunciar_inicio(enviar=enviados.append)
		self.assertIn("Bus 900: servicio gpio arranco", texto)
		self.assertEqual(enviados, [texto])

	def test_la_salida_invertida_cuenta_el_orden_fisico_como_salida(self):
		gpio.salida_invertida = True
		estado = gpio.nuevo_estado_barra()
		gpio.evento_barra(estado, "se", "sube", 0, 180, "ps")
		gpio.evento_barra(estado, "ss", "sube", 20, 180, "ps")
		gpio.evento_barra(estado, "val", "sube", 40, 180, "ps")
		gpio.evento_barra(estado, "se", "baja", 260, 180, "ps")
		gpio.evento_barra(estado, "ss", "baja", 300, 180, "ps")
		decision, _ = gpio.cerrar_si_listo(estado, 180, 300 + gpio.PUENTE_MS)
		gpio.anotar_marca(gpio.monitores["ps"], decision)
		self.assertEqual(decision, "salida")
		self.assertEqual(gpio.monitores["ps"]["salidas"], 1)

	def test_de_noche_no_hay_alertas_y_la_salida_si_se_invierte(self):
		gpio.hora_costa_rica = lambda: 22
		directorio = tempfile.mkdtemp()
		ruta = os.path.join(directorio, "unidad_srv.txt")
		with open(ruta, "w") as handle:
			handle.write("900\n")
		gpio.UNIDAD_FILE = ruta
		gpio.monitores["ps"]["entradas"] = 30
		gpio.monitores["ps"]["salidas"] = 2
		monitor, momento = monitor_con_dos_activos("val")
		gpio.monitores["pe"] = monitor
		enviados = []
		insertados = []
		gpio.revisar_monitores(
			momento=momento,
			enviar=enviados.append,
			consultar=lambda unidad: None,
			insertar=insertados.append,
		)
		self.assertEqual(enviados, [])
		self.assertEqual(insertados, ["900"])
		self.assertTrue(gpio.salida_invertida)

	def test_a_las_siete_de_la_manana_vuelve_el_aviso(self):
		monitor, momento = monitor_con_dos_activos("val")
		gpio.hora_costa_rica = lambda: 6
		self.assertEqual(gpio.plan_revision(monitor, "pe", "900", momento, 0), [])
		gpio.hora_costa_rica = lambda: 7
		self.assertEqual(len(gpio.plan_revision(monitor, "pe", "900", momento, 0)), 1)

	def test_el_arranque_avisa_de_noche(self):
		gpio.hora_costa_rica = lambda: 23
		directorio = tempfile.mkdtemp()
		ruta = os.path.join(directorio, "unidad_srv.txt")
		with open(ruta, "w") as handle:
			handle.write("900\n")
		gpio.UNIDAD_FILE = ruta
		enviados = []
		texto = gpio.anunciar_inicio(enviar=enviados.append)
		self.assertIn("servicio gpio arranco", texto)
		self.assertEqual(enviados, [texto])

	def test_la_puerta_de_entrada_no_cambia_de_lado(self):
		self.assertEqual(gpio.sensor_para_conteo("pe", "se", True), "se")
		self.assertEqual(gpio.sensor_para_conteo("ps", "se", True), "ss")
		self.assertEqual(gpio.sensor_para_conteo("ps", "val", True), "val")


if __name__ == "__main__":
	unittest.main()
