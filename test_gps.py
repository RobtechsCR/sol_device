import os
import tempfile
import time
import unittest

import pynmea2

import gps


def sentencia(cuerpo):
	checksum = 0
	for caracter in cuerpo:
		checksum ^= ord(caracter)
	return "$" + cuerpo + "*%02X" % checksum


class PosicionGpsTest(unittest.TestCase):
	def setUp(self):
		self.directorio = tempfile.TemporaryDirectory()
		self.gps_file = os.path.join(self.directorio.name, "gps.txt")
		self.km_file = os.path.join(self.directorio.name, "km.txt")
		self.unidad_original = gps.UNIDAD_FILE
		gps.GPS_FILE = self.gps_file
		gps.KM_FILE = self.km_file
		gps.UNIDAD_FILE = os.path.join(self.directorio.name, "unidad.txt")
		gps.ultima_velocidad = 0.0
		gps.calidadgps = 0
		gps.ultimo_fix_epoch = None
		gps.ultimo_fix_lat = None
		gps.ultimo_fix_lon = None
		gps.candidato_fix = None
		gps.log_reciente = []
		gps.proximo_intento_aviso = 0
		gps.aviso_sin_fix_activo = False
		gps.olvidar_aviso()
		gps._temporales_limpiados = False
		gps.atomic_write(self.gps_file, "Latitud:9.9044991667,Longitud: -84.1270158333,Velocidad: 0.071")
		gps.atomic_write(self.km_file, "10")

	def tearDown(self):
		gps.UNIDAD_FILE = self.unidad_original
		self.directorio.cleanup()

	def texto(self):
		with open(self.gps_file, "r") as handle:
			return handle.read()

	def test_gnrmc_actualiza_aunque_no_sea_gprmc(self):
		linea = sentencia("GNRMC,123519.00,A,0955.0000,N,08410.0000,W,20.0,90.0,191126,,,A")
		gps.handle_line(None, linea)
		self.assertIn("9.9044991667", self.texto())
		gps.handle_line(None, linea)
		texto = self.texto()
		self.assertIn("Latitud:9.916666666666666", texto)
		self.assertNotIn("9.9044991667", texto)
		self.assertIn("Velocidad: 37.04", texto)

	def test_gga_con_poca_precision_tambien_se_guarda(self):
		linea = sentencia("GPGGA,123519,1000.0000,N,08400.0000,W,1,08,5.5,545.4,M,46.9,M,,")
		gps.handle_line(None, linea)
		gps.handle_line(None, linea)
		self.assertIn("Latitud:10.0", self.texto())
		self.assertGreater(gps.calidadgps, 2)

	def test_sin_cobertura_no_borra_la_ultima_posicion(self):
		linea = sentencia("GPGGA,123519,,,,,0,00,99.9,,,,,,")
		gps.handle_line(None, linea)
		self.assertIn("9.9044991667", self.texto())

	def test_no_deja_archivos_temporales(self):
		viejo = os.path.join(self.directorio.name, "tmpabcd1234.tmp")
		with open(viejo, "w") as handle:
			handle.write("viejo")
		antiguo = time.time() - 120
		os.utime(viejo, (antiguo, antiguo))
		gps._temporales_limpiados = False
		gps.atomic_write(self.gps_file, "Latitud:10,Longitud: -84,Velocidad: 1")
		gps.atomic_write(self.gps_file, "Latitud:10,Longitud: -84,Velocidad: 1")
		nombres = os.listdir(self.directorio.name)
		self.assertFalse(any(nombre.endswith(".tmp") for nombre in nombres))
		self.assertFalse(os.path.exists(viejo))
		with open(self.gps_file, "r") as handle:
			self.assertEqual(handle.read(), "Latitud:10,Longitud: -84,Velocidad: 1")

	def test_un_error_de_kilometraje_no_impide_guardar(self):
		def falla(*args):
			raise ValueError("km")

		original = gps.actualizar_km
		gps.actualizar_km = falla
		try:
			linea = sentencia("GPRMC,123519.00,A,1001.0000,N,08401.0000,W,1.0,90.0,191126,,,A")
			gps.handle_line(None, linea)
			gps.handle_line(None, linea)
		finally:
			gps.actualizar_km = original
		self.assertIn("Latitud:10.016666666666667", self.texto())

	def test_un_rmc_sin_fix_no_cambia_la_posicion(self):
		linea = sentencia("GNRMC,123519.00,V,1005.0000,N,08420.0000,W,20.0,90.0,191126,,,A")
		gps.handle_line(None, linea)
		self.assertIn("9.9044991667", self.texto())
		self.assertNotIn("Fix:", self.texto())

	def test_una_coordenada_fuera_de_costa_rica_no_se_guarda(self):
		linea = sentencia("GNRMC,123519.00,A,2000.0000,N,08410.0000,W,1.0,90.0,191126,,,A")
		gps.handle_line(None, linea)
		self.assertIn("9.9044991667", self.texto())
		self.assertNotIn("Fix:", self.texto())
		self.assertTrue(any("fuera de Costa Rica" in linea for linea in gps.log_reciente))

	def test_un_salto_imposible_no_reemplaza_el_fix(self):
		gps.ultimo_fix_epoch = time.time()
		gps.ultimo_fix_lat = 9.93
		gps.ultimo_fix_lon = -84.08
		linea = sentencia("GNRMC,123519.00,A,1038.0000,N,08526.4000,W,1.0,90.0,191126,,,A")
		gps.handle_line(None, linea)
		self.assertIn("9.9044991667", self.texto())
		self.assertTrue(any("salto imposible" in linea for linea in gps.log_reciente))

	def test_un_fix_valido_queda_marcado_con_la_hora(self):
		antes = time.time()
		linea = sentencia("GNRMC,123519.00,A,0955.0000,N,08410.0000,W,1.0,90.0,191126,,,A")
		gps.handle_line(None, linea)
		self.assertNotIn("Fix:", self.texto())
		gps.handle_line(None, linea)
		texto = self.texto()
		self.assertIn("Latitud:9.916666666666666", texto)
		epoch = int(texto.split("Fix:", 1)[1].strip())
		self.assertGreaterEqual(epoch, int(antes))
		self.assertLessEqual(epoch, int(time.time()) + 1)

	def test_avisa_despues_de_una_hora_sin_fix(self):
		ahora = 1700000000
		gps.atomic_write(self.gps_file, "Latitud:9.93,Longitud: -84.08,Velocidad: 0\nFix:%d" % (ahora - 3700))
		gps.atomic_write(gps.UNIDAD_FILE, "457\n")
		gps.log_reciente.append("sin datos del puerto")
		enviados = []

		def enviar(mensaje, conectar=None, importar=None):
			enviados.append(mensaje)
			return True

		self.assertTrue(gps.vigilar_sin_fix(ahora, enviar))
		self.assertEqual(len(enviados), 1)
		self.assertIn("Bus 457: gps sin fix desde", enviados[0])
		self.assertIn("sin datos del puerto", enviados[0])
		self.assertFalse(gps.vigilar_sin_fix(ahora + 7200, enviar))
		self.assertEqual(len(enviados), 1)
		os.unlink(gps.ruta_aviso())
		self.assertFalse(gps.vigilar_sin_fix(ahora + 7201, enviar))
		self.assertEqual(len(enviados), 1)
		self.assertTrue(gps.aviso_sin_fix_pendiente())
		self.assertTrue(gps.avisar_fix_recuperado(9.93, -84.08, ahora + 7300, enviar))
		self.assertEqual(len(enviados), 2)
		self.assertIn("Bus 457: gps con fix valido", enviados[1])
		self.assertIn("9.93000,-84.08000", enviados[1])
		self.assertFalse(gps.avisar_fix_recuperado(9.93, -84.08, ahora + 7400, enviar))
		self.assertEqual(len(enviados), 2)

	def test_no_avisa_antes_de_una_hora(self):
		ahora = 1700000000
		gps.atomic_write(self.gps_file, "Latitud:9.93,Longitud: -84.08,Velocidad: 0\nFix:%d" % (ahora - 1800))
		enviados = []

		def enviar(mensaje, conectar=None, importar=None):
			enviados.append(mensaje)
			return True

		self.assertFalse(gps.vigilar_sin_fix(ahora, enviar))
		self.assertEqual(enviados, [])

	def test_el_aviso_va_al_numero_de_soporte(self):
		class Conexion:
			def __init__(self):
				self.params = None

			def cursor(self):
				return self

			def execute(self, sql, params):
				self.params = params

			def commit(self):
				pass

			def close(self):
				pass

		conexion = Conexion()
		self.assertTrue(gps.enviar_mensaje_gps("Bus 457: gps sin fix desde 2026-12-17 12:00. sin puerto", conectar=lambda config: conexion))
		self.assertEqual(conexion.params[0], "50687465171")
		self.assertEqual(conexion.params[2], 0)
		self.assertEqual(conexion.params[3], "SOL_DEVICE")
		self.assertIn("gps sin fix", conexion.params[1])


if __name__ == "__main__":
	unittest.main()
