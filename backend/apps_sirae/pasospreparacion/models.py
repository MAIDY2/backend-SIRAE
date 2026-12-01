from django.db import models


class pasospreparacion(models.Model):
    id = models.AutoField(primary_key=True)
    id_plato = models.IntegerField()
    componente = models.CharField(max_length=150, blank=True, default='')
    numero_paso = models.CharField(max_length=100)
    descripcion = models.TextField()

    def __str__(self):
        comp = f"[{self.componente}] " if self.componente else ""
        return f"pasospreparacion {self.numero_paso} - {comp}{self.descripcion}"