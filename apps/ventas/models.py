from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone


class CuentaBancariaEmpresa(models.Model):
    banco = models.CharField(max_length=120)
    titular = models.CharField(max_length=160)
    tipo_cuenta = models.CharField(max_length=80)
    numero_cuenta = models.CharField(max_length=80)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'CuentaBancariaEmpresa'
        verbose_name = 'cuenta bancaria de la empresa'
        verbose_name_plural = 'cuentas bancarias de la empresa'

    def __str__(self):
        """Representa la cuenta mediante el banco y su número."""
        return f'{self.banco} · {self.numero_cuenta}'


class PresupuestoAlquiler(models.Model):
    solicitud = models.OneToOneField(
        'alquileres.SolicitudAlquiler',
        on_delete=models.PROTECT,
        related_name='presupuesto',
    )
    tarifa_periodo = models.PositiveBigIntegerField(
        blank=True, default=0, validators=[MinValueValidator(0)]
    )
    importe_renta = models.PositiveBigIntegerField(
        blank=True, default=0, validators=[MinValueValidator(0)]
    )
    deposito_garantia = models.PositiveBigIntegerField(
        blank=True, default=0, validators=[MinValueValidator(0)]
    )
    mora_total = models.PositiveBigIntegerField(
        blank=True, default=0,
        validators=[MinValueValidator(0)],
    )
    creado_en = models.DateTimeField(default=timezone.now, editable=False)
    mora_actualizada_en = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        db_table = 'PresupuestoAlquiler'
        ordering = ('-creado_en', '-id')
        verbose_name = 'presupuesto de alquiler'
        verbose_name_plural = 'presupuestos de alquiler'

    @property
    def importe_total(self):
        """Suma renta, depósito y mora registrada del presupuesto."""
        return self.importe_renta + self.deposito_garantia + self.mora_total

    @property
    def mora_aplicable(self):
        """Obtiene la mora registrada o calcula la vigente según la política y el retorno."""
        solicitud = self.solicitud
        if solicitud.fecha_retorno or not solicitud.politica_mora_aplica:
            return self.mora_total
        return self.calcular_mora(solicitud.dias_atraso_actual)

    @property
    def importe_total_actual(self):
        """Suma renta, depósito y mora aplicable en el momento actual."""
        return self.importe_renta + self.deposito_garantia + self.mora_aplicable

    @property
    def total_pagado(self):
        """Suma todos los pagos registrados del presupuesto."""
        return self.pagos.aggregate(total=Sum('monto'))['total'] or 0

    @property
    def saldo_pendiente(self):
        """Suma los saldos pendientes usando la mora registrada."""
        return (self.renta_pendiente + self.deposito_pendiente
                + self.saldo_por_concepto('mora', actual=False))

    @property
    def saldo_pendiente_actual(self):
        """Suma los saldos pendientes usando la mora aplicable actual."""
        return self.renta_pendiente + self.deposito_pendiente + self.saldo_por_concepto('mora')

    def pagado_por_concepto(self, concepto):
        """Suma los pagos registrados para el concepto indicado."""
        return sum((p.monto for p in self.pagos.all() if p.concepto == concepto), 0)

    def saldo_por_concepto(self, concepto, *, actual=True):
        """Calcula el saldo no negativo del concepto usando la mora elegida."""
        limite = {'renta': self.importe_renta, 'deposito': self.deposito_garantia,
                  'mora': self.mora_aplicable if actual else self.mora_total}[concepto]
        return max(limite - self.pagado_por_concepto(concepto), 0)

    @property
    def renta_pendiente(self):
        """Devuelve el saldo pendiente de renta."""
        return self.saldo_por_concepto('renta')

    @property
    def deposito_pendiente(self):
        """Devuelve el saldo pendiente del depósito de garantía."""
        return self.saldo_por_concepto('deposito')

    @property
    def deposito_reembolsado(self):
        """Suma los reembolsos de depósito registrados."""
        return self.reembolsos_deposito.aggregate(
            total=Sum('monto')
        )['total'] or 0

    @property
    def deposito_pagado(self):
        """Suma los pagos recibidos por depósito."""
        return self.pagos.filter(
            concepto='deposito'
        ).aggregate(total=Sum('monto'))['total'] or 0

    @property
    def deposito_por_reembolsar(self):
        """Calcula el depósito recibido que aún no se ha reembolsado."""
        return max(
            self.deposito_pagado - self.deposito_reembolsado,
            0,
        )

    @property
    def renta_reembolsada(self):
        """Suma los reembolsos de renta registrados."""
        return self.reembolsos_renta.aggregate(
            total=Sum('monto')
        )['total'] or 0

    @property
    def renta_por_reembolsar(self):
        """Calcula la renta recibida que aún no se ha reembolsado."""
        return max(
            self.pagado_por_concepto('renta') - self.renta_reembolsada,
            0,
        )

    @property
    def tarifa_diaria_equivalente(self):
        """Convierte la tarifa del plan a su equivalente diario."""
        if self.solicitud.plan == 'semanal':
            return self.tarifa_periodo / Decimal('7')
        if self.solicitud.plan == 'mensual':
            return self.tarifa_periodo / Decimal('30')
        return self.tarifa_periodo

    def calcular_mora(self, dias_atraso):
        """Calcula la mora por días de atraso con las tasas de cada tramo."""
        primeros_dias = min(max(dias_atraso, 0), 3)
        dias_adicionales = max(dias_atraso - 3, 0)
        factor = Decimal(primeros_dias) * Decimal('0.10')
        factor += Decimal(dias_adicionales) * Decimal('0.20')
        return int(Decimal(self.tarifa_diaria_equivalente * factor).quantize(
            Decimal('1'), rounding=ROUND_HALF_UP
        ))

    def __str__(self):
        """Representa el presupuesto y su solicitud mediante sus identificadores."""
        return f'Presupuesto #{self.pk} - Solicitud #{self.solicitud_id}'


class PagoAlquiler(models.Model):
    CONCEPTOS = [
        ('renta', 'Renta'),
        ('deposito', 'Depósito de garantía'),
        ('mora', 'Mora'),
    ]
    METODOS = [
        ('efectivo', 'Efectivo'),
        ('transferencia', 'Transferencia'),
        ('tarjeta', 'Tarjeta'),
        ('otro', 'Otro'),
    ]

    presupuesto = models.ForeignKey(
        PresupuestoAlquiler,
        on_delete=models.PROTECT,
        related_name='pagos',
    )
    concepto = models.CharField(
        max_length=12, choices=CONCEPTOS, default='renta'
    )
    monto = models.PositiveBigIntegerField(
        blank=True,
        default=0,
        validators=[MinValueValidator(0)],
    )
    metodo = models.CharField(max_length=20, choices=METODOS)
    referencia = models.CharField(max_length=120, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='pagos_alquiler_registrados',
    )
    creado_en = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = 'PagoAlquiler'
        ordering = ('-creado_en', '-id')
        verbose_name = 'pago de alquiler'
        verbose_name_plural = 'pagos de alquiler'

    def clean(self):
        """Impide que el pago exceda el saldo del concepto correspondiente."""
        super().clean()
        if not self.presupuesto_id or self.monto is None:
            return
        presupuesto = self.presupuesto
        if self.concepto == 'renta':
            limite = presupuesto.importe_renta
        elif self.concepto == 'deposito':
            limite = presupuesto.deposito_garantia
        else:
            limite = presupuesto.mora_aplicable
        pagos_existentes = presupuesto.pagos.filter(
            concepto=self.concepto
        ).exclude(pk=self.pk).aggregate(total=Sum('monto'))['total'] or 0
        if pagos_existentes + self.monto > limite:
            raise ValidationError({
                'monto': 'El pago supera el saldo pendiente de ese concepto.'
            })

    def save(self, *args, **kwargs):
        """Valida el pago completo antes de guardarlo."""
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        """Representa el pago por su monto y presupuesto."""
        return f'Pago de {self.monto} para el presupuesto #{self.presupuesto_id}'


class TransferenciaPago(models.Model):
    CONCEPTO_TOTAL = 'total'
    ESTADOS = [
        ('pendiente', 'Pendiente de revisión'),
        ('aprobada', 'Aprobada'),
        ('rechazada', 'Rechazada'),
    ]

    presupuesto = models.ForeignKey(
        PresupuestoAlquiler,
        on_delete=models.PROTECT,
        related_name='transferencias',
    )
    concepto = models.CharField(
        max_length=12,
        choices=PagoAlquiler.CONCEPTOS + [(CONCEPTO_TOTAL, 'Pago total')],
        default=CONCEPTO_TOTAL,
    )
    monto = models.PositiveBigIntegerField(validators=[MinValueValidator(1)])
    monto_renta = models.PositiveBigIntegerField(default=0)
    monto_deposito = models.PositiveBigIntegerField(default=0)
    referencia = models.CharField(max_length=120, blank=True)
    cliente = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='transferencias_enviadas',
    )
    estado = models.CharField(
        max_length=10,
        choices=ESTADOS,
        default='pendiente',
    )
    observacion = models.CharField(max_length=1000, blank=True)
    creado_en = models.DateTimeField(default=timezone.now, editable=False)
    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='transferencias_revisadas',
    )
    revisado_en = models.DateTimeField(null=True, blank=True)
    pago = models.OneToOneField(
        PagoAlquiler,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='transferencia_origen',
    )
    pago_deposito = models.OneToOneField(
        PagoAlquiler,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='transferencia_deposito_origen',
    )

    class Meta:
        db_table = 'TransferenciaPago'
        ordering = ('-creado_en', '-id')
        constraints = [
            models.UniqueConstraint(
                fields=['presupuesto', 'concepto'],
                condition=models.Q(estado='pendiente'),
                name='uq_transferencia_concepto_pendiente',
            ),
        ]

    def __str__(self):
        """Representa la transferencia por su identificador y estado."""
        return f'Transferencia #{self.pk} · {self.get_estado_display()}'


class ComprobanteTransferencia(models.Model):
    CONCEPTOS = [
        ('total', 'Pago total'),
        ('renta', 'Renta'),
        ('deposito', 'Depósito'),
    ]

    transferencia = models.ForeignKey(
        TransferenciaPago,
        on_delete=models.CASCADE,
        related_name='comprobantes',
    )
    concepto = models.CharField(
        max_length=12,
        choices=CONCEPTOS,
        default='total',
    )
    imagen = models.ImageField(upload_to='transferencias/%Y/%m/')
    creado_en = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = 'ComprobanteTransferencia'
        ordering = ('creado_en', 'id')


class ReembolsoDeposito(models.Model):
    METODOS = PagoAlquiler.METODOS

    presupuesto = models.ForeignKey(
        PresupuestoAlquiler,
        on_delete=models.PROTECT,
        related_name='reembolsos_deposito',
    )
    monto = models.PositiveBigIntegerField(
        blank=True,
        default=0,
        validators=[MinValueValidator(0)],
    )
    metodo = models.CharField(max_length=20, choices=METODOS)
    referencia = models.CharField(max_length=120, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='reembolsos_deposito_registrados',
    )
    creado_en = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = 'ReembolsoDeposito'
        ordering = ('-creado_en', '-id')
        verbose_name = 'reembolso de depósito'
        verbose_name_plural = 'reembolsos de depósitos'

    def clean(self):
        """Valida el estado de la solicitud y el saldo reembolsable del depósito."""
        super().clean()
        if not self.presupuesto_id or self.monto is None:
            return
        presupuesto = self.presupuesto
        if (
            not presupuesto.solicitud.fecha_retorno
            and not (
                presupuesto.solicitud.estado == 'Cancelada'
                and presupuesto.solicitud.cancelada_por_mantenimiento
                and not presupuesto.solicitud.fecha_salida
            )
        ):
            raise ValidationError(
                'El depósito solo se puede reembolsar después de registrar el retorno.'
            )
        pagos_deposito = presupuesto.pagos.filter(
            concepto='deposito'
        ).aggregate(total=Sum('monto'))['total'] or 0
        reembolsos_previos = presupuesto.reembolsos_deposito.exclude(
            pk=self.pk
        ).aggregate(total=Sum('monto'))['total'] or 0
        if reembolsos_previos + self.monto > pagos_deposito:
            raise ValidationError({
                'monto': 'El reembolso no puede superar el depósito recibido y aún no devuelto.'
            })

    def save(self, *args, **kwargs):
        """Valida el reembolso de depósito antes de guardarlo."""
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        """Representa el reembolso de depósito por monto y presupuesto."""
        return f'Reembolso de {self.monto} para el presupuesto #{self.presupuesto_id}'


class ReembolsoRenta(models.Model):
    METODOS = PagoAlquiler.METODOS

    presupuesto = models.ForeignKey(
        PresupuestoAlquiler,
        on_delete=models.PROTECT,
        related_name='reembolsos_renta',
    )
    monto = models.PositiveBigIntegerField(
        blank=True,
        default=0,
        validators=[MinValueValidator(0)],
    )
    metodo = models.CharField(max_length=20, choices=METODOS)
    referencia = models.CharField(max_length=120, blank=True)
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='reembolsos_renta_registrados',
    )
    creado_en = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        db_table = 'ReembolsoRenta'
        ordering = ('-creado_en', '-id')
        verbose_name = 'reembolso de renta'
        verbose_name_plural = 'reembolsos de renta'

    def clean(self):
        """Valida la cancelación por mantenimiento y el saldo reembolsable de renta."""
        super().clean()
        if not self.presupuesto_id or self.monto is None:
            return
        solicitud = self.presupuesto.solicitud
        if not (
            solicitud.estado == 'Cancelada'
            and solicitud.cancelada_por_mantenimiento
            and solicitud.fecha_salida is None
        ):
            raise ValidationError('La renta solo se reembolsa por cancelación antes de la entrega por mantenimiento.')
        pagos_renta = self.presupuesto.pagos.filter(
            concepto='renta'
        ).aggregate(total=Sum('monto'))['total'] or 0
        reembolsos_previos = self.presupuesto.reembolsos_renta.exclude(
            pk=self.pk
        ).aggregate(total=Sum('monto'))['total'] or 0
        if reembolsos_previos + self.monto > pagos_renta:
            raise ValidationError({
                'monto': 'El reembolso no puede superar la renta recibida y aún no devuelta.'
            })

    def save(self, *args, **kwargs):
        """Valida el reembolso de renta antes de guardarlo."""
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        """Representa el reembolso de renta por monto y presupuesto."""
        return f'Reembolso de renta de {self.monto} para el presupuesto #{self.presupuesto_id}'
