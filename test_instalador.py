import os
import stat
import subprocess
import tempfile
import unittest


RAIZ = os.path.dirname(os.path.abspath(__file__))
INSTALADOR = os.path.join(RAIZ, "instalar.sh")

SALIDA_DOCKER = """Get:1 https://mirrors.aliyun.com/docker-ce/linux/ubuntu jammy InRelease [48.5 kB]
Err:1 https://mirrors.aliyun.com/docker-ce/linux/ubuntu jammy InRelease
  The following signatures couldn't be verified because the public key is not available: NO_PUBKEY 7EA0A9C3F273FCD8
Hit:2 http://repo.huaweicloud.com/ubuntu-ports jammy InRelease
Reading package lists...
W: GPG error: https://mirrors.aliyun.com/docker-ce/linux/ubuntu jammy InRelease: The following signatures couldn't be verified because the public key is not available: NO_PUBKEY 7EA0A9C3F273FCD8
E: The repository 'https://mirrors.aliyun.com/docker-ce/linux/ubuntu jammy InRelease' is not signed.
"""

SALIDA_RED = """Err:1 http://repo.huaweicloud.com/ubuntu-ports jammy InRelease
  Could not resolve 'repo.huaweicloud.com'
E: Failed to fetch http://repo.huaweicloud.com/ubuntu-ports/dists/jammy/InRelease
"""


class InstaladorTest(unittest.TestCase):
	def funciones(self):
		with open(INSTALADOR, "r") as handle:
			texto = handle.read()
		inicio = texto.index("apt_get() {")
		fin = texto.index("pip_instalar() {")
		return "set -euo pipefail\n" + texto[inicio:fin]

	def correr(self, salida, codigo, argumentos):
		directorio = tempfile.mkdtemp()
		falso = os.path.join(directorio, "apt-get")
		with open(falso, "w") as handle:
			handle.write("#!/bin/bash\n")
			handle.write("cat <<'EOF'\n")
			handle.write(salida)
			handle.write("EOF\n")
			handle.write("exit %d\n" % codigo)
		os.chmod(falso, os.stat(falso).st_mode | stat.S_IEXEC)
		guion = self.funciones() + "\napt_get %s\n" % argumentos
		entorno = os.environ.copy()
		entorno["PATH"] = directorio + os.pathsep + entorno.get("PATH", "")
		return subprocess.run(
			["bash", "-c", guion],
			cwd=RAIZ,
			env=entorno,
			capture_output=True,
			text=True,
		)

	def test_un_repositorio_ajeno_sin_firma_no_detiene_la_actualizacion(self):
		resultado = self.correr(SALIDA_DOCKER, 100, "update")
		self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)
		self.assertIn("El instalador continua", resultado.stdout)

	def test_si_ubuntu_no_responde_la_actualizacion_falla(self):
		resultado = self.correr(SALIDA_RED, 100, "update")
		self.assertNotEqual(resultado.returncode, 0)
		self.assertIn("Failed to fetch", resultado.stdout)

	def test_un_fallo_al_instalar_no_se_ignora(self):
		resultado = self.correr(SALIDA_DOCKER, 100, "install -y git")
		self.assertNotEqual(resultado.returncode, 0)
		self.assertIn("NO_PUBKEY", resultado.stdout)


if __name__ == "__main__":
	unittest.main()
