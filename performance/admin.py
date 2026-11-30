from datetime import date
from .forms import ActivityForm
from django.contrib import admin, messages

from organization.models import Delegation, Employee
from .models import Period, CatalogItem, Meta, Commitment, Activity, Evidence, Validation
from .scoping import is_unrestricted


def _unrestricted(request):
    """
    True si request.user es Administrador en cualquiera de sus dos formas
    (superuser técnico de Django, o miembro del grupo "Administrador") y por
    lo tanto no aplica ninguna restricción -- ni de Delegación ni de rol
    (Decisión 6: "Administrador no tiene restricción de ninguna de las dos
    dimensiones").

    Antes _sin_restriccion (Decisión 13: renombrado a inglés).

    Corrección (revisión cruzada): antes de esto, este chequeo doble vivía
    SOLO acá dentro y de forma duplicada -- has_add_permission /
    has_change_permission de ValidationAdmin y la acción de Fase 5 miraban
    únicamente is_superuser o _is_verifier() por separado, sin el grupo
    Administrador. Con un usuario Administrador que no fuera también
    superuser técnico (posible en producción, aunque no en el seed actual,
    donde admin_sgr es ambas cosas), esos otros dos puntos lo habrían
    bloqueado igual, contradiciendo la Decisión 6. Se centraliza acá y se
    reutiliza en los tres lugares.
    """
    # Decisión 31: la definición vive en scoping.py y la comparte el scoping
    # de las vistas web, para que web y Admin no puedan volver a divergir.
    return is_unrestricted(request.user)


class _NoEmployee:
    """
    Sentinel devuelto por _user_delegation() para el caso "usuario sin
    Employee asociado y sin _unrestricted()" (Decision 6, caso borde,
    capa 2).

    Antes _SinFuncionario (Decisión 13: renombrado a inglés).

    Corrección de seguridad (Bug 2, revisión posterior a la primera entrega
    de Fase 6): antes de esto, este caso devolvía None, el mismo valor que
    "sin restricción" (superuser/Administrador). get_queryset() y los
    has_change_permission/has_delete_permission de los tres ModelAdmin
    interpretaban ambos None de la misma forma con `if delegation is None:
    return qs` / `return True`, así que un User sin Employee -- ej. un
    createsuperuser manual sin is_superuser=True, o cualquier cuenta de
    staff creada fuera del seed -- terminaba viendo y pudiendo modificar
    TODOS los registros de TODAS las Delegaciones, exactamente lo opuesto
    de lo que exige la Decisión 6 ("scoping por Delegación" es la regla; la
    única excepción explícita es Administrador vía _unrestricted()).

    Se usa una clase sentinel en vez de, por ejemplo, un string mágico o un
    objeto Delegation "vacío", porque necesita ser un valor que:
    - sea trivialmente distinguible de None (para no romper la rama de
      "sin restricción" real) y de cualquier instancia real de Delegation
      (para que `== delegation.pk` de las comparaciones existentes falle
      limpio en vez de coincidir por accidente), y
    - no requiera cambiar la firma pública de _user_delegation() ni
      el tipo de dato que ya devuelve en el resto de los casos (sigue
      devolviendo None o una Delegation real; esto es un tercer valor
      posible del mismo return, no un cambio de contrato).
    """
    pass


_NO_EMPLOYEE = _NoEmployee()


def _user_delegation(request):
    """
    Antes _delegacion_del_usuario (Decisión 13: renombrado a inglés).

    Devuelve:
    - None si el usuario no tiene restricción (superuser/Administrador --
      ver _unrestricted): "sin restricción de Delegación", se usa
      exclusivamente para decidir si se filtra o no, nunca se compara
      contra un campo delegation=None real.
    - _NO_EMPLOYEE si el usuario no tiene Employee asociado (caso
      borde Decision 6) y tampoco es Administrador/superuser: a
      diferencia de None, este valor NO habilita bypass de scoping --
      ver _NoEmployee arriba (Bug 2). Quien llama debe negar acceso
      (qs.none() / False) en vez de tratarlo como ausencia de Delegación.
    - la Delegation real del Employee en cualquier otro caso.
    """
    if _unrestricted(request):
        return None
    if not hasattr(request.user, "employee"):
        return _NO_EMPLOYEE
    return request.user.employee.delegation


def _is_verifier(request):
    """Antes _es_verificador (Decisión 13: renombrado a inglés)."""
    return request.user.groups.filter(name="Verificador").exists()


class EvidenceInline(admin.TabularInline):
    """Inline principal (Plan Fase 5): Evidence dentro de ActivityAdmin.
    Antes EvidenciaInline (Decisión 13)."""
    model = Evidence
    extra = 0
    exclude = ('photo_stage',)


class ValidationInline(admin.StackedInline):
    """Inline adicional (Decisión 3 / Plan Fase 5): Validation dentro de
    EvidenceAdmin. Validation.evidence es OneToOneField (relación 1:0..1,
    Decisión 10) -> Django limita este inline a una sola fila como máximo,
    coherente con el diseño sin necesitar max_num explícito.
    Antes ValidacionInline (Decisión 13)."""
    model = Validation
    extra = 0


@admin.register(Period)
class PeriodAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    list_display = ('start_date', 'end_date', 'status', 'computable_days', 'parameters_version')
    search_fields = ('status',)
    list_filter = ('status',)
    ordering = ('-start_date',)


# --- Fase 2, paso 2.5: registro de CatalogItem, Meta y Commitment ---
# Mismo patrón que ya usan organization/admin.py y el resto de este
# archivo: list_display, search_fields, list_filter, ordering, y
# list_select_related cuando hay FK involucradas. Los tres se registran
# juntos en este paso porque los tres modelos ya existen a esta altura
# del plan de trabajo (pasos 2.1, 2.2/2.3 y 2.4 respectivamente) -- no
# porque tengan relación funcional entre sí.
#
# Permisos (decisión pendiente, no un olvido): seed_sgr.py NO otorga a
# los grupos Delegado/Funcionario/Verificador ningún permiso de modelo
# sobre CatalogItem, Meta ni Commitment, así que hoy solo el superusuario
# puede verlas y gestionarlas desde el Admin (los demás reciben 403).
# Definir quién gestiona el catálogo, las metas y los compromisos de cada
# delegación es una decisión de negocio que además se cruza con el
# scoping por Delegación de la Fase 5 -- no se inventa acá.

@admin.register(CatalogItem)
class CatalogItemAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    #
    # `category` en list_filter: hoy solo existe la categoría 'attention'
    # (paso 2.1), pero el propio modelo está pensado para crecer con más
    # categorías en Eva 3 (sub_attention, service, activity_type) -- el
    # filtro por categoría es lo que hace útil el listado cuando eso
    # ocurra, no solo para el estado actual con una sola categoría.
    list_display = ('name', 'category', 'is_active')
    search_fields = ('name',)
    list_filter = ('category', 'is_active')
    ordering = ('category', 'name')


@admin.register(Meta)
class MetaAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    list_display = ('item_name', 'position', 'period', 'target_value', 'unit', 'weight')
    search_fields = ('item_name',)
    list_filter = ('position', 'period')
    ordering = ('period', 'position', 'item_name')
    list_select_related = ('position', 'period')


@admin.register(Commitment)
class CommitmentAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    #
    # list_filter sigue el mismo criterio que ActivityAdmin más abajo
    # (employee__delegation, status, period): status primero porque RF-018
    # fija un conjunto cerrado de 4 valores, ideal para filtrar: y
    # delegation/due_date porque HU-14 ("monitorear compromisos
    # pendientes... por delegación") y HU-12 ("acotar por... rango de
    # fechas") ya piden exactamente esas dos formas de acotar la lista.
    list_display = (
        'id', 'origin', 'requester', 'territory', 'responsible',
        'delegation', 'due_date', 'status',
    )
    search_fields = (
        'origin', 'requester', 'territory', 'observation',
        'responsible__name', 'responsible__institutional_id',
    )
    list_filter = ('status', 'delegation', 'due_date')
    ordering = ('-due_date',)
    list_select_related = ('delegation', 'responsible')

    # --- Patch 5 (Decisión 18): scoping por Delegación y permisos ---
    # Mismo patrón que ActivityAdmin, con la diferencia de que el filtro
    # es directo sobre Commitment.delegation (fuente de verdad, Decisión
    # de diseño del paso 2.4) y no por employee__delegation. Se filtra por
    # la delegación propia del compromiso, no por la de su responsable
    # actual: si HU-15 reasignara el responsable a otra delegación, el
    # compromiso seguiría visible para la delegación que lo originó.
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        delegation = _user_delegation(request)
        if delegation is None:
            return qs
        if delegation is _NO_EMPLOYEE:
            # Bug 2 (ver _NoEmployee): sin Employee no hay Delegación
            # contra la cual comparar -> ningún registro, no todos.
            return qs.none()
        return qs.filter(delegation=delegation)

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is None:
            return True  # obj=None es la vista de lista, no un registro puntual
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False
        return obj.delegation_id == delegation.pk

    def has_delete_permission(self, request, obj=None):
        # Decisión 20 (Fase 3): antes devolvía siempre False (Decisión 18:
        # "el borrado será lógico al implementarse la Fase 3"). Ahora que
        # Commitment tiene borrado lógico, "eliminar" solo esconde el
        # registro (deleted_at) y no destruye el rastro, así que se decide
        # con el mismo patrón que has_change_permission: permiso de modelo
        # (delete_commitment, solo Administrador en el seed) + Delegación.
        if not super().has_delete_permission(request, obj):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False
        return obj.delegation_id == delegation.pk

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Sin esto, un Funcionario de una Delegación podía crear un
        # compromiso asignado a otra: has_add_permission solo valida el
        # permiso de modelo, no la delegación (en el alta todavía no hay
        # `obj` contra el cual comparar). Se limitan las dos FK que
        # determinan el ámbito. clean() ya exige que responsible.delegation
        # coincida con delegation, así que ambos desplegables se acotan a
        # la misma Delegación del usuario.
        delegation = _user_delegation(request)
        if db_field.name == 'delegation':
            if delegation is _NO_EMPLOYEE:
                kwargs['queryset'] = Delegation.objects.none()
            elif delegation is not None:
                kwargs['queryset'] = Delegation.objects.filter(pk=delegation.pk)
        if db_field.name == 'responsible':
            if delegation is _NO_EMPLOYEE:
                kwargs['queryset'] = Employee.objects.none()
            elif delegation is not None:
                kwargs['queryset'] = Employee.objects.filter(delegation=delegation)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    form = ActivityForm
    def get_form(self, request, obj=None, **kwargs):
        form_class = super().get_form(request, obj, **kwargs)
        
        class _ActivityAdminForm(form_class):
            def __init__(self_inner, *args, **inner_kwargs):
                inner_kwargs['user'] = request.user
                super().__init__(*args, **inner_kwargs)
        return _ActivityAdminForm

    list_display = (
        'id', 'date', 'employee', 'period', 'meta', 'activity_type',
        'attention', 'sub_attention', 'service', 'status',
    )
    search_fields = (
        'request_description', 'action_taken', 'contact_name',
        'employee__name', 'employee__institutional_id',
    )
    list_filter = ('employee__delegation', 'status', 'period')
    ordering = ('-date',)
    list_select_related = ('employee', 'employee__delegation', 'period', 'meta', 'attention')

    inlines = [EvidenceInline]

    # --- Fase 6, scoping por Delegación y permisos por objeto ---
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        delegation = _user_delegation(request)
        if delegation is None:
            return qs
        if delegation is _NO_EMPLOYEE:
            # Bug 2: un User sin Employee asociado y sin
            # _unrestricted() no tiene Delegación contra la cual
            # comparar -- la Decisión 6 dice "scoping por Delegación" como
            # regla general, y el único exento es Administrador, no este
            # caso. Sin fila Employee no hay Delegación de la que
            # "vea todo lo de su Delegación": el resultado correcto es
            # ningún registro, no todos.
            return qs.none()
        return qs.filter(employee__delegation=delegation, evidence_mode=Activity.EvidenceMode.LEGACY)

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is None:
            return True  # obj=None es la vista de lista, no un registro puntual
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False  # Bug 2: sin Delegación contra qué comparar -> denegar
        return obj.employee.delegation_id == delegation.pk

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False  # Bug 2: mismo criterio que has_change_permission arriba
        return obj.employee.delegation_id == delegation.pk


@admin.register(Evidence)
class EvidenceAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    list_display = ('code', 'activity', 'date', 'review_status')
    search_fields = ('code', 'activity__request_description')
    list_filter = ('review_status', 'date')
    ordering = ('-date',)
    list_select_related = ('activity',)

    # Decisión 33: el código lo genera el sistema (RF-011) y es editable=False,
    # así que el Admin solo puede mostrarlo. `readonly_fields` lo saca del
    # formulario; `fields` lo deja primero, porque solo con `readonly_fields`
    # iría al final.
    fields = ('code', 'activity', 'file', 'date', 'metadata', 'review_status')
    readonly_fields = ('code',)

    # --- Fase 5, lo único que agrega esta fase ---
    inlines = [ValidationInline]
    actions = ['approve_evidence_in_bulk']

    # --- Fase 6, scoping por Delegación y permisos por objeto ---
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        delegation = _user_delegation(request)
        if delegation is None:
            return qs
        if delegation is _NO_EMPLOYEE:
            # Bug 2: ver comentario equivalente en ActivityAdmin.get_queryset.
            return qs.none()
        return qs.filter(
            activity__employee__delegation=delegation, activity__evidence_mode=Activity.EvidenceMode.LEGACY,
        )

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False  # Bug 2: mismo criterio que en ActivityAdmin
        return obj.activity.employee.delegation_id == delegation.pk

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False  # Bug 2: mismo criterio que en ActivityAdmin
        return obj.activity.employee.delegation_id == delegation.pk

    @admin.action(description='Aprobar evidencias seleccionadas en lote')
    def approve_evidence_in_bulk(self, request, queryset):
        """Decisión 9 de decisiones.md, seguida exactamente:

        Crea una Validation NUEVA (result=True, employee=verificador
        actual, date=hoy) solo para las Evidences seleccionadas que:
          (a) no tengan ya una Validation asociada, Y
          (b) tengan archivo cargado.
        Ambos casos que no cumplen se EXCLUYEN del procesamiento y se
        reportan por separado en el mensaje — nunca se hace
        update_or_create sobre una Validation existente (pisaría un
        resultado previo, ej. un rechazo, sin dejar rastro).

        Antes aprobar_evidencias_en_lote (Decisión 13: renombrado a
        inglés).

        NOTA — Decisión 9-bis (decisiones.md): además de crear la
        Validation, esta acción marca Evidence.review_status =
        'aprobada' (Evidence.REVIEW_STATUS_APROBADA, Decisión 30) en las evidencias efectivamente procesadas. Las
        evidencias EXCLUIDAS (ya validadas o sin archivo) no tocan
        review_status bajo ningún motivo.

        NOTA — restricción por grupo Verificador (Decisión 6/9): esta
        acción todavía NO valida en Fase 5 que request.user pertenezca al
        grupo Verificador. Eso es explícitamente Fase 6
        (Plan_Proyecto_SGR_Fusionado.md, sección Fase 6, punto 3). En Fase
        5 la acción es funcional para cualquier staff con permiso de
        cambiar Evidence; la restricción de grupo se agrega ENCIMA de este
        mismo método en Fase 6, no reemplazándolo.
        """
        # --- Fase 6, Paso 4a: restricción de rol ---
        # Bypass de Administrador/superuser vía _unrestricted(): sin esto,
        # admin_sgr (que el seed no agrega al grupo Verificador) quedaría
        # bloqueado para ejecutar esta acción, contradiciendo la Decisión 6.
        if not (_is_verifier(request) or _unrestricted(request)):
            self.message_user(
                request,
                "Solo el grupo Verificador puede ejecutar esta acción.",
                level=messages.ERROR,
            )
            return

        # request.user.employee puede lanzar RelatedObjectDoesNotExist
        # si un User sin fila Employee ejecuta la acción (Decisión 6,
        # caso borde). El seed de Fase 3 cubre a los 3 usuarios de prueba,
        # pero un superuser creado manualmente vía createsuperuser durante
        # debugging no tendría Employee propio.
        if not hasattr(request.user, 'employee'):
            self.message_user(
                request,
                "Tu usuario no tiene un Employee asociado, por lo que "
                "no puede quedar registrado como verificador de la "
                "Validation. Pide que se cree tu fila de Employee "
                "antes de usar esta acción.",
                level=messages.ERROR,
            )
            return

        verifier = request.user.employee

        already_validated = []
        deleted_validation = []
        without_file = []
        processed = []

        for evidence in queryset:
            # hasattr, no evidence.validation is None: Validation.evidence
            # es OneToOneField -> acceder al atributo inverso sin fila
            # relacionada lanza RelatedObjectDoesNotExist, no devuelve None
            # (mismo patrón de caso borde que Decisión 6, aplicado aquí a
            # Evidence.validation en vez de a User.employee).
            if hasattr(evidence, 'validation'):
                # Decisión 20: el accesor inverso no filtra los eliminados,
                # así que una Validation eliminada lógicamente también llega
                # acá. Sigue ocupando el 1:0..1 de la evidencia (no se puede
                # crear otra), y se reporta aparte para que el mensaje no
                # diga "ya tiene validación" sobre una que el usuario no ve.
                if evidence.validation.deleted_at is not None:
                    deleted_validation.append(evidence.code)
                else:
                    already_validated.append(evidence.code)
                continue
            if not evidence.file:
                without_file.append(evidence.code)
                continue

            Validation.objects.create(
                evidence=evidence,
                employee=verifier,
                decision='Aprobada',
                date=date.today(),
                result=True,
            )
            # Decisión 9-bis (ver docstring): solo las procesadas cambian
            # review_status. Las excluidas quedan intactas.
            evidence.review_status = Evidence.REVIEW_STATUS_APROBADA
            evidence.save(update_fields=['review_status'])
            processed.append(evidence.code)

        parts = [f"{len(processed)} evidencia(s) aprobada(s)."]
        if already_validated:
            parts.append(
                f"{len(already_validated)} omitida(s) por ya tener validación: "
                f"{', '.join(already_validated)}."
            )
        if deleted_validation:
            parts.append(
                f"{len(deleted_validation)} omitida(s) porque su validación "
                f"fue eliminada y sigue ocupando el lugar: "
                f"{', '.join(deleted_validation)}."
            )
        if without_file:
            parts.append(
                f"{len(without_file)} omitida(s) por no tener archivo "
                f"cargado: {', '.join(without_file)}."
            )

        level = messages.SUCCESS if processed else messages.WARNING
        self.message_user(request, ' '.join(parts), level=level)


@admin.register(Validation)
class ValidationAdmin(admin.ModelAdmin):
    # Fase 5 y 6 extienden esta clase — no la dupliques
    list_display = ('id', 'evidence', 'employee', 'decision', 'result', 'date', 'version')
    search_fields = ('evidence__code', 'employee__name', 'notes')
    list_filter = ('decision', 'result', 'date')
    ordering = ('-date',)
    list_select_related = ('evidence', 'employee')

    # --- Fase 6, scoping por Delegación y restricción de rol Verificador ---
    def get_queryset(self, request):
        qs = super().get_queryset(request)
        delegation = _user_delegation(request)
        if delegation is None:
            return qs
        if delegation is _NO_EMPLOYEE:
            # Bug 2: ver comentario equivalente en ActivityAdmin.get_queryset.
            return qs.none()
        return qs.filter(evidence__activity__employee__delegation=delegation)

    def has_add_permission(self, request):
        if not super().has_add_permission(request):
            return False
        return _is_verifier(request) or _unrestricted(request)

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if not (_is_verifier(request) or _unrestricted(request)):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False  # Bug 2: mismo criterio que en ActivityAdmin/EvidenceAdmin
        return obj.evidence.activity.employee.delegation_id == delegation.pk

    def has_delete_permission(self, request, obj=None):
        # Decisión 20 (Fase 3), que reemplaza a la Decisión 12: antes nadie
        # podía borrar una Validation para no perder el rastro de una
        # revisión ya emitida. Con borrado lógico la fila sigue en la base
        # de datos (solo se esconde), así que ese riesgo ya no existe y se
        # decide con el mismo patrón que has_change_permission: rol +
        # permiso de modelo (delete_validation, solo Administrador en el
        # seed) + Delegación.
        if not super().has_delete_permission(request, obj):
            return False
        if not (_is_verifier(request) or _unrestricted(request)):
            return False
        if obj is None:
            return True
        delegation = _user_delegation(request)
        if delegation is None:
            return True
        if delegation is _NO_EMPLOYEE:
            return False
        return obj.evidence.activity.employee.delegation_id == delegation.pk

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Sin esto, el desplegable de "Evidence" en
        # /admin/performance/validation/add/ mostraba TODAS las Evidences
        # de ambas Delegaciones, y has_add_permission no alcanza a impedir
        # que un Verificador cree una Validation sobre una Evidence ajena a
        # su Delegación (has_add_permission solo valida rol, no delegación,
        # porque en el alta todavía no existe un `obj` contra qué
        # comparar). Se filtra acá, que es el único lugar del que se
        # dispone de la Evidence concreta antes de guardar.
        if db_field.name == "evidence":
            delegation = _user_delegation(request)
            if delegation is _NO_EMPLOYEE:
                # Bug 2: sin Delegación contra qué comparar -> no se ofrece
                # ninguna Evidence en el desplegable (coherente con que
                # has_add_permission ya debería bloquear a este usuario
                # salvo que además sea Verificador; si lo es igual no
                # tiene Delegación propia con la que filtrar, así que no
                # hay conjunto seguro de Evidences que mostrarle).
                kwargs["queryset"] = Evidence.objects.none()
            elif delegation is not None:
                kwargs["queryset"] = Evidence.objects.filter(
                    activity__employee__delegation=delegation,
                    activity__evidence_mode=Activity.EvidenceMode.LEGACY,
                )
        # Corrección (Fase 6, Paso 4c): mismo problema que "evidence" de
        # arriba, pero para "employee" -- sin esto, cualquier Verificador
        # podía asignar la Validation a un Employee ajeno a su Delegación
        # (o que ni siquiera pertenece al grupo Verificador), porque
        # has_add_permission solo valida rol y formfield_for_foreignkey no
        # tocaba este campo. Se filtra a Employees que pertenecen al
        # grupo Verificador y, si el usuario tiene Delegación propia, a
        # los de esa misma Delegación.
        if db_field.name == "employee":
            kwargs["queryset"] = Employee.objects.filter(
                user__groups__name="Verificador"
            ).distinct()
            delegation = _user_delegation(request)
            if delegation is _NO_EMPLOYEE:
                # Bug 2: mismo criterio que "evidence" arriba -- sin
                # Delegación propia no hay subconjunto seguro de
                # Employees-Verificador que ofrecer.
                kwargs["queryset"] = kwargs["queryset"].none()
            elif delegation is not None:
                kwargs["queryset"] = kwargs["queryset"].filter(
                    delegation=delegation
                )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)
