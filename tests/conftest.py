import os
import tempfile

# Debe fijarse antes de importar la app
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="fc-test-")
os.environ["COOKIE_SECURE"] = "false"
