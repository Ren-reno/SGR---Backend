import re

from django import forms
from django.db.models import Q
from django.utils import timezone

from organization.models import Delegation, Employee
from .models import Activity, ActivityReview, CatalogItem, Commitment, Evidence, Meta, Validation
from .scoping import scope_delegations_for_user, scope_queryset_for_user
from .validators import validate_registration_photo

# Solo dígitos y los separadores habituales de un teléfono; al menos 7
# dígitos (evita "1" o "abc" en un campo opcional que, si se llena, debe
# servir para llamar).
_PHONE_CHARS = re.compile(r'^[0-9+()\-\s]+$')
_MIN_PHONE_DIGITS = 7


class ActivityForm(forms.ModelForm):

    class Meta:
        model = Activity
        fields = (
            'employee', 'period', 'meta', 'activity_type', 'service',
            'attention', 'sub_attention', 'date', 'request_description',
            'action_taken', 'contact_name', 'contact_phone', 'status',
        )
        labels = {
            'employee': 'Funcionario',
            'period': 'Período',
            'meta': 'Meta',
            'activity_type': 'Tipo de actividad',
            'service': 'Servicio',
            'attention': 'Tipo de atención',
            'sub_attention': 'Sub atención',
            'date': 'Fecha',
            'request_description': 'Solicitud / problema',
            'action_taken': 'Acción realizada',
            'contact_name': 'Nombre de contacto',
            'contact_phone': 'Teléfono de contacto',
            'status': 'Estado',
        }
        help_texts = {
            'meta': 'Opcional: una actividad aporta a una sola meta.',
            'date': 'Debe caer dentro del período elegido.',
        }
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'request_description': forms.Textarea(attrs={'rows': 3, 'maxlength': 3000}),
            'action_taken': forms.Textarea(attrs={'rows': 3, 'maxlength': 3000}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['employee'].queryset = scope_queryset_for_user(
            Employee.objects.all(), user, delegation_lookup='',
        ).order_by('name')
        self.fields['meta'].queryset = Meta.objects.select_related(
            'position', 'period'
        ).order_by('item_name')

        attention_qs = CatalogItem.objects.filter(
            category=CatalogItem.CATEGORY_ATTENTION
        )
        active = attention_qs.filter(is_active=True)
        if self.instance.pk and self.instance.attention_id:
            active = active | attention_qs.filter(pk=self.instance.attention_id)
        self.fields['attention'].queryset = active.distinct().order_by('name')

    def clean_contact_phone(self):
        phone = self.cleaned_data['contact_phone'].strip()
        if not phone:
            return phone
        digits = sum(ch.isdigit() for ch in phone)
        if not _PHONE_CHARS.match(phone) or digits < _MIN_PHONE_DIGITS:
            raise forms.ValidationError(
                'Ingrese un teléfono válido (solo dígitos, espacios, +, -, '
                f'paréntesis; al menos {_MIN_PHONE_DIGITS} dígitos).'
            )
        return phone

    def clean(self):
        cleaned = super().clean()
        employee = cleaned.get('employee')
        date = cleaned.get('date')
        description = (cleaned.get('request_description') or '').strip()
        activity_type = cleaned.get('activity_type')
        if employee and date and activity_type and description:
            duplicates = Activity.objects.filter(
                employee=employee, date=date, activity_type=activity_type,
                request_description__iexact=description,
            ).exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError(
                    'Ya existe una actividad con el mismo funcionario, '
                    'fecha, tipo y solicitud.'
                )
        return cleaned


class ActivityDraftForm(ActivityForm):
    class Meta(ActivityForm.Meta):
        fields = (*ActivityForm.Meta.fields, 'evidence_mode')
        labels = {**ActivityForm.Meta.labels, 'evidence_mode': 'Evidencia requerida'}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        self.fields['employee'].queryset = Employee.objects.filter(user=user)
        self.fields['meta'].queryset = self.fields['meta'].queryset.filter(position=user.employee.position)
        status = self.instance.status if self.instance.pk else Activity.STATUS_DRAFT
        for name, value in (('employee', user.employee.pk), ('status', status)):
            self.initial[name] = value
            self.fields[name].disabled = True
            self.fields[name].widget = forms.HiddenInput()
        self.fields['evidence_mode'].required = True
        self.fields['evidence_mode'].choices = [
            (mode.value, mode.label) for mode in Activity.EvidenceMode if mode.value
        ]
        if not self.instance.pk:
            self.initial['evidence_mode'] = Activity.EvidenceMode.REQUIRED_PAIR
            self.initial['date'] = timezone.localdate()

    def clean_date(self):
        date = self.cleaned_data['date']
        if date > timezone.localdate():
            raise forms.ValidationError('La fecha de la actividad no puede ser futura.')
        return date

    def clean(self):
        data = super().clean()
        meta = data.get('meta')
        period = data.get('period')
        if meta and period and meta.period_id != period.pk:
            self.add_error('meta', 'Selecciona una meta del período de la actividad.')
        return data


class ActivityPhotosForm(forms.Form):
    before = forms.FileField(label='Antes', required=False, validators=[validate_registration_photo])
    after = forms.FileField(label='Después', required=False, validators=[validate_registration_photo])
    review_revision = forms.IntegerField(required=False, min_value=0, max_value=2**63 - 1, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('before', 'after'):
            self.fields[name].widget.attrs.update(accept='.jpg,.jpeg,.png,.webp', **{'data-photo-input': ''})


def _activity_label(activity):

    return (
        f'#{activity.pk} · {activity.date:%d/%m/%Y} · '
        f'{activity.employee} · {activity.activity_type}'
    )


class EvidenceForm(forms.ModelForm):

    class Meta:
        model = Evidence
        fields = ('activity', 'file', 'date', 'metadata')
        labels = {
            'activity': 'Actividad',
            'file': 'Archivo',
            'date': 'Fecha',
            'metadata': 'Metadatos',
        }
        help_texts = {
            'date': 'No puede ser futura ni anterior a la fecha de la actividad.',
            'metadata': 'Opcional: descripción del archivo, cámara, lugar, etc.',
        }
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'metadata': forms.Textarea(attrs={'rows': 3, 'maxlength': 2000}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields['activity'].queryset = scope_queryset_for_user(
            Activity.objects.filter(evidence_mode=Activity.EvidenceMode.LEGACY).select_related('employee'), user,
            delegation_lookup='employee__',
        ).order_by('-date', '-pk')
        self.fields['activity'].label_from_instance = _activity_label
        # Textos del widget de archivo en español (los de Django salen en
        # inglés porque LANGUAGE_CODE es en-us).
        self.fields['file'].widget.initial_text = 'Archivo actual'
        self.fields['file'].widget.input_text = 'Reemplazar por'

    def clean(self):
        cleaned = super().clean()
        activity = cleaned.get('activity')
        date = cleaned.get('date')
        if date:
            # `localdate()` sigue `settings.TIME_ZONE` ('America/Santiago',
            # Decisión 27): es la fecha de hoy de quien usa el sistema.
            if date > timezone.localdate():
                self.add_error('date', 'La fecha de la evidencia no puede ser futura.')
            elif activity and date < activity.date:
                self.add_error(
                    'date',
                    'La fecha de la evidencia no puede ser anterior a la de '
                    f'su actividad ({activity.date:%d/%m/%Y}).',
                )
        return cleaned


DECISION_APPROVED = 'Aprobada'
DECISION_REJECTED = 'Rechazada'
DECISION_CORRECTION = 'Corrección solicitada'
DECISION_CHOICES = (
    (DECISION_APPROVED, DECISION_APPROVED),
    (DECISION_REJECTED, DECISION_REJECTED),
    (DECISION_CORRECTION, DECISION_CORRECTION),
)

VERIFIER_GROUP = 'Verificador'


class ActivityReviewForm(forms.ModelForm):
    review_revision = forms.IntegerField(required=False, min_value=0, max_value=2**63 - 1, widget=forms.HiddenInput)

    class Meta:
        model = ActivityReview
        fields = ('decision', 'notes', 'review_revision')
        labels = {'notes': 'Observación'}
        widgets = {'notes': forms.Textarea(attrs={'rows': 4})}

    def clean(self):
        data = super().clean()
        decision = data.get('decision')
        if decision in (ActivityReview.Decision.CORRECTION, ActivityReview.Decision.REJECTED) and not data.get('notes'):
            self.add_error('notes', 'Escribe una observación para solicitar una corrección o rechazar la actividad.')
        return data


class ValidationForm(forms.ModelForm):

    decision = forms.ChoiceField(
        label='Decisión',
        choices=(('', 'Seleccione una decisión'),) + DECISION_CHOICES,
    )

    class Meta:
        model = Validation
        fields = ('evidence', 'employee', 'decision', 'date', 'notes')
        labels = {
            'evidence': 'Evidencia',
            'employee': 'Verificador',
            'date': 'Fecha de la revisión',
            'notes': 'Observación',
        }
        help_texts = {
            'date': 'No puede ser futura ni anterior a la fecha de la evidencia.',
            'notes': 'Obligatoria al rechazar o solicitar corrección.',
        }
        widgets = {
            'date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'notes': forms.Textarea(attrs={'rows': 3, 'maxlength': 2000}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        editing = bool(self.instance.pk)

        if editing:
            # Solo su propia evidencia, para que el campo deshabilitado siga
            # validando contra su queryset.
            evidence_qs = Evidence.objects.filter(pk=self.instance.evidence_id)
        else:
            evidence_qs = Evidence.objects.filter(
                validation__isnull=True, activity__evidence_mode=Activity.EvidenceMode.LEGACY,
            )
        evidence = self.fields['evidence']
        evidence.queryset = scope_queryset_for_user(
            evidence_qs, user, delegation_lookup='activity__employee__',
        ).select_related('activity__employee').order_by('-date', 'code')
        evidence.label_from_instance = lambda obj: (
            f'{obj.activity.code} · {obj.code} · {obj.date:%d/%m/%Y} · {obj.activity.employee.name}'
        )
        evidence.error_messages['invalid_choice'] = (
            'Esta evidencia no está disponible: ya tiene una validación o '
            'no pertenece a su Delegación.'
        )
        if editing:
            evidence.disabled = True
            evidence.help_text = (
                'La evidencia no se puede cambiar una vez validada.'
            )

        employee = self.fields['employee']
        employee.queryset = scope_queryset_for_user(
            Employee.objects.filter(user__groups__name=VERIFIER_GROUP).distinct(),
            user, delegation_lookup='',
        ).order_by('name')
        employee.error_messages['invalid_choice'] = (
            'Seleccione un verificador de la lista.'
        )

        self.fields['date'].widget.attrs['max'] = timezone.localdate().isoformat()

        if not editing:
            # Comodidad: quien revisa suele ser quien registra, y la fecha
            # habitual es hoy. Solo son valores iniciales; el servidor valida
            # lo que llegue.
            own = employee.queryset.filter(user=user).first()
            if own is not None:
                self.initial.setdefault('employee', own.pk)
            self.initial.setdefault('date', timezone.localdate())

    def clean_evidence(self):
        evidence = self.cleaned_data['evidence']
        # Mismo criterio que la Decisión 9(b) para la acción masiva: no se
        # revisa una evidencia sin archivo. Solo al crear; una revisión ya
        # emitida se puede editar aunque el archivo se haya quitado después.
        if not self.instance.pk and not evidence.file:
            raise forms.ValidationError(
                'La evidencia no tiene archivo cargado; no se puede validar.'
            )
        return evidence

    def clean_notes(self):
        return self.cleaned_data['notes'].strip()

    def clean(self):
        cleaned = super().clean()
        decision = cleaned.get('decision')
        date = cleaned.get('date')
        evidence = cleaned.get('evidence')

        if decision:
            # RN-009: solo una validación aprobada aporta puntaje.
            self.instance.result = decision == DECISION_APPROVED
            # CA-02 / HU-11: el rechazo conserva y muestra el motivo; pedir
            # una corrección sin decir cuál no le sirve a quien la recibe.
            if decision != DECISION_APPROVED and not cleaned.get('notes'):
                self.add_error(
                    'notes',
                    'La observación es obligatoria al rechazar o solicitar '
                    'corrección.',
                )

        if date:
            if date > timezone.localdate():
                self.add_error('date', 'La fecha de la revisión no puede ser futura.')
            elif evidence and date < evidence.date:
                self.add_error(
                    'date',
                    'La revisión no puede ser anterior a la fecha de la '
                    f'evidencia ({evidence.date:%d/%m/%Y}).',
                )
        return cleaned


def _active_or_current(queryset, current_pk=None):

    condition = Q(is_active=True)
    if current_pk is not None:
        condition |= Q(pk=current_pk)
    return queryset.filter(condition)


class CommitmentForm(forms.ModelForm):

    class Meta:
        model = Commitment
        fields = (
            'delegation', 'responsible', 'origin', 'requester', 'territory',
            'due_date', 'support_area', 'status', 'observation',
        )
        labels = {
            'delegation': 'Delegación',
            'responsible': 'Responsable',
            'origin': 'Origen',
            'requester': 'Solicitante',
            'territory': 'Territorio',
            'due_date': 'Fecha comprometida',
            'support_area': 'Área de apoyo',
            'status': 'Estado',
            'observation': 'Observación',
        }
        help_texts = {
            'delegation': 'Debe ser la Delegación del responsable.',
            'due_date': 'No puede ser anterior a hoy (al registrar o al cambiarla).',
        }
        widgets = {
            'due_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'observation': forms.Textarea(attrs={'rows': 3, 'maxlength': 2000}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        # Solo vigentes (Decisión 32). Al editar se conserva lo que el
        # compromiso ya tiene asignado aunque hoy esté inactivo; en un alta
        # (sin `pk`) no hay nada que conservar. El scoping va primero: el valor
        # conservado también tiene que pertenecer a la Delegación del usuario.
        saved = self.instance if self.instance.pk else None
        delegations = _active_or_current(
            scope_delegations_for_user(Delegation.objects.all(), user),
            saved.delegation_id if saved else None,
        ).order_by('name')
        self.fields['delegation'].queryset = delegations
        self.fields['responsible'].queryset = _active_or_current(
            scope_queryset_for_user(
                Employee.objects.all(), user, delegation_lookup='',
            ),
            saved.responsible_id if saved else None,
        ).order_by('name')
        # Alta con una sola Delegación posible (el caso de todo usuario acotado
        # a la suya, o sea quien no es Administrador): queda preseleccionada. `self.initial` ya trae la
        # clave `delegation` en None en un formulario nuevo, por eso no se
        # pregunta "si no está", sino "si está vacía".
        if not self.instance.pk and self.initial.get('delegation') is None:
            only = list(delegations[:2])
            if len(only) == 1:
                self.initial['delegation'] = only[0].pk

    def clean_due_date(self):
        due_date = self.cleaned_data['due_date']
        # RF-016: compromisos FUTUROS. Solo se exige al registrar o cuando la
        # fecha cambia: un compromiso vencido tiene que seguir siendo
        # editable (p. ej. pasarlo a "Realizado") sin tocar su fecha.
        # `localdate()` sigue `settings.TIME_ZONE` ('America/Santiago', Decisión 27).
        creating = self.instance.pk is None
        if (creating or 'due_date' in self.changed_data) \
                and due_date < timezone.localdate():
            raise forms.ValidationError(
                'La fecha comprometida no puede ser anterior a hoy.'
            )
        return due_date

    def clean(self):
        cleaned = super().clean()
        responsible = cleaned.get('responsible')
        due_date = cleaned.get('due_date')
        origin = cleaned.get('origin')
        requester = cleaned.get('requester')
        territory = cleaned.get('territory')
        if responsible and due_date and origin and requester and territory:
            # Duplicado: mismo responsable, fecha, origen, solicitante y
            # territorio. Protege del doble clic en "Guardar" y de
            # re-ingresar lo ya registrado. `objects` excluye los eliminados
            # lógicamente (Decisión 20), y en edición se excluye la propia
            # fila. `iexact` en SQLite ignora mayúsculas solo en ASCII
            # ('PÉREZ' no coincide con 'Pérez'), igual que en ActivityForm.
            duplicates = Commitment.objects.filter(
                responsible=responsible, due_date=due_date,
                origin__iexact=origin, requester__iexact=requester,
                territory__iexact=territory,
            ).exclude(pk=self.instance.pk)
            if duplicates.exists():
                raise forms.ValidationError(
                    'Ya existe un compromiso con el mismo responsable, '
                    'fecha, origen, solicitante y territorio.'
                )
        return cleaned
