from django.core.files.uploadhandler import FileUploadHandler, SkipFile

from configuracion.models import LimitesSubida


class LimiteUploadHandler(FileUploadHandler):
    """Deja de escribir en disco un fichero que supera el límite o de alguien sin acceso.

    Es necesario aquí porque el cuerpo se lee antes de llegar a la vista (control CSRF).
    """

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        if not self._puede():
            raise SkipFile
        if not hasattr(self, "maximo"):
            self.maximo = LimitesSubida.actual().max_zip_mb * 1024 * 1024
            self.request.ficheros_grandes = []
        self.recibido = 0
        # La API solo admite un fichero. Se descarta al llegar sus datos: hacerlo aquí cerraría
        # también el primero.
        self.sobra = hasattr(self, "visto") and hasattr(self.request, "token_api")
        self.visto = True

    def _puede(self):
        # En la API el token ya se ha comprobado.
        if getattr(self.request, "token_api", None) is not None:
            return True
        usuario = getattr(self.request, "user", None)
        return usuario is not None and usuario.is_authenticated and usuario.es_gestor

    def receive_data_chunk(self, raw_data, start):
        if self.sobra:
            self.request.ficheros_de_mas = True
            raise SkipFile
        self.recibido += len(raw_data)
        if self.recibido > self.maximo:
            self.request.ficheros_grandes.append(self.file_name)
            raise SkipFile
        return raw_data

    def file_complete(self, file_size):
        return None
