from django.core.files.uploadhandler import FileUploadHandler, SkipFile

from configuracion.models import LimitesSubida


class LimiteUploadHandler(FileUploadHandler):
    """Deja de escribir en disco un fichero que supera el límite o de alguien sin acceso.

    Es necesario aquí porque el cuerpo se lee antes de llegar a la vista (control CSRF).
    """

    def new_file(self, *args, **kwargs):
        super().new_file(*args, **kwargs)
        usuario = getattr(self.request, "user", None)
        if usuario is None or not usuario.is_authenticated or not usuario.es_gestor:
            raise SkipFile
        if not hasattr(self, "maximo"):
            self.maximo = LimitesSubida.actual().max_zip_mb * 1024 * 1024
            self.request.ficheros_grandes = []
        self.recibido = 0

    def receive_data_chunk(self, raw_data, start):
        self.recibido += len(raw_data)
        if self.recibido > self.maximo:
            self.request.ficheros_grandes.append(self.file_name)
            raise SkipFile
        return raw_data

    def file_complete(self, file_size):
        return None
