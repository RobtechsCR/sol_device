import unittest

import gpio


def entrada(estado, inicio, umbral=80, largo=120):
	gpio.registrar_evento(estado, "se", "sube", inicio, umbral)
	gpio.registrar_evento(estado, "ss", "sube", inicio + 20, umbral)
	gpio.registrar_evento(estado, "val", "sube", inicio + 40, umbral)
	gpio.registrar_evento(estado, "se", "baja", inicio + largo, umbral)
	fin = inicio + largo + 40
	gpio.registrar_evento(estado, "ss", "baja", fin, umbral)
	return gpio.cerrar_si_listo(estado, umbral, fin + gpio.PUENTE_MS)


def salida(estado, inicio, umbral=180, largo=260):
	gpio.registrar_evento(estado, "ss", "sube", inicio, umbral)
	gpio.registrar_evento(estado, "se", "sube", inicio + 20, umbral)
	gpio.registrar_evento(estado, "val", "sube", inicio + 40, umbral)
	gpio.registrar_evento(estado, "ss", "baja", inicio + largo, umbral)
	fin = inicio + largo + 40
	gpio.registrar_evento(estado, "se", "baja", fin, umbral)
	return gpio.cerrar_si_listo(estado, umbral, fin + gpio.PUENTE_MS)


class ConteoBarrasTest(unittest.TestCase):
	def test_entrada_con_las_tres_senales_cuenta_una_vez(self):
		estado = gpio.nuevo_estado_barra()
		decision, duracion = entrada(estado, 0)
		self.assertEqual(decision, "entrada")
		self.assertGreater(duracion, 80)
		self.assertIsNone(gpio.registrar_evento(estado, "val", "baja", 220, 80)[0])

	def test_salida_invierte_el_orden(self):
		estado = gpio.nuevo_estado_barra()
		decision, duracion = salida(estado, 0)
		self.assertEqual(decision, "salida")
		self.assertGreater(duracion, 180)

	def test_sin_validacion_no_cuenta(self):
		estado = gpio.nuevo_estado_barra()
		gpio.registrar_evento(estado, "se", "sube", 0, 80)
		gpio.registrar_evento(estado, "ss", "sube", 20, 80)
		gpio.registrar_evento(estado, "se", "baja", 120, 80)
		decision, _ = gpio.registrar_evento(estado, "ss", "baja", 160, 80)
		self.assertIsNone(decision)
		self.assertIsNone(estado["ultima_cuenta"])

	def test_validacion_dentro_de_dos_segundos_si_cuenta(self):
		estado = gpio.nuevo_estado_barra()
		gpio.registrar_evento(estado, "se", "sube", 0, 80)
		gpio.registrar_evento(estado, "ss", "sube", 20, 80)
		gpio.registrar_evento(estado, "se", "baja", 120, 80)
		gpio.registrar_evento(estado, "ss", "baja", 160, 80)
		decision, _ = gpio.registrar_evento(estado, "val", "sube", 1000, 80)
		self.assertEqual(decision, "entrada")

	def test_validacion_despues_de_dos_segundos_se_omite(self):
		estado = gpio.nuevo_estado_barra()
		gpio.registrar_evento(estado, "se", "sube", 0, 80)
		gpio.registrar_evento(estado, "ss", "sube", 20, 80)
		gpio.registrar_evento(estado, "se", "baja", 120, 80)
		gpio.registrar_evento(estado, "ss", "baja", 160, 80)
		decision, _ = gpio.registrar_evento(estado, "val", "sube", 2500, 80)
		self.assertEqual(decision, "tardia")
		self.assertIsNone(estado["ultima_cuenta"])

	def test_un_pulso_de_10_ms_no_cuenta(self):
		estado = gpio.nuevo_estado_barra()
		gpio.registrar_evento(estado, "se", "sube", 0, 80)
		gpio.registrar_evento(estado, "ss", "sube", 2, 80)
		gpio.registrar_evento(estado, "val", "sube", 3, 80)
		gpio.registrar_evento(estado, "se", "baja", 10, 80)
		decision, _ = gpio.registrar_evento(estado, "ss", "baja", 12, 80)
		self.assertIsNone(decision)
		self.assertIsNone(gpio.cerrar_si_listo(estado, 80, 12 + gpio.PUENTE_MS)[0])
		self.assertIsNone(estado["ultima_cuenta"])

	def test_otra_marca_10_ms_despues_no_cuenta(self):
		estado = gpio.nuevo_estado_barra()
		self.assertEqual(entrada(estado, 0)[0], "entrada")
		decision, _ = entrada(estado, 170)
		self.assertEqual(decision, "fantasma")

	def test_el_pasajero_anterior_no_borra_la_marca_nueva(self):
		estado = gpio.nuevo_estado_barra()
		self.assertEqual(entrada(estado, 0)[0], "entrada")
		decision, _ = entrada(estado, 5000)
		self.assertEqual(decision, "entrada")

	def test_la_puerta_de_salida_exige_mas_duracion(self):
		estado = gpio.nuevo_estado_barra()
		decision, _ = salida(estado, 0, umbral=180, largo=100)
		self.assertEqual(decision, "fantasma")
		decision, _ = salida(estado, 1000, umbral=180, largo=260)
		self.assertEqual(decision, "salida")

	def test_los_pasos_y_las_manos_cuentan_una_sola_entrada(self):
		estado = gpio.nuevo_estado_barra()
		umbral = 80
		gpio.registrar_evento(estado, "se", "sube", 0, umbral)
		gpio.registrar_evento(estado, "se", "baja", 10, umbral)
		gpio.registrar_evento(estado, "se", "sube", 50, umbral)
		gpio.registrar_evento(estado, "ss", "sube", 55, umbral)
		gpio.registrar_evento(estado, "val", "sube", 70, umbral)
		gpio.registrar_evento(estado, "val", "baja", 85, umbral)
		gpio.registrar_evento(estado, "val", "sube", 100, umbral)
		gpio.registrar_evento(estado, "ss", "baja", 150, umbral)
		gpio.registrar_evento(estado, "ss", "sube", 250, umbral)
		gpio.registrar_evento(estado, "se", "baja", 250, umbral)
		gpio.registrar_evento(estado, "val", "baja", 250, umbral)
		gpio.registrar_evento(estado, "se", "sube", 260, umbral)
		gpio.registrar_evento(estado, "se", "baja", 285, umbral)
		gpio.registrar_evento(estado, "ss", "baja", 325, umbral)
		decision, _ = gpio.cerrar_si_listo(estado, umbral, 325 + gpio.PUENTE_MS)
		self.assertEqual(decision, "entrada")
		self.assertIsNone(gpio.cerrar_si_listo(estado, umbral, 900)[0])

	def test_sin_el_sensor_de_entrada_no_hay_salida(self):
		estado = gpio.nuevo_estado_barra()
		gpio.registrar_evento(estado, "ss", "sube", 0, 180)
		gpio.registrar_evento(estado, "val", "sube", 20, 180)
		gpio.registrar_evento(estado, "ss", "baja", 260, 180)
		decision, _ = gpio.registrar_evento(estado, "val", "baja", 300, 180)
		self.assertIsNone(decision)
		self.assertIsNone(estado["ultima_cuenta"])


if __name__ == "__main__":
	unittest.main()
