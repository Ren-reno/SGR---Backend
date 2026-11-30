"""CRUD web de Evidence: listar, crear y editar (Fase 6, paso 6.2) y eliminar
(Fase 6, paso 6.3 / Fase 7, Decisión 28). Incluye filtros en el listado
(Fase 9).

Mismo patrón que `views/activity.py`.

Capas de control, todas del lado del servidor:
- Permiso de modelo (`PermissionRequiredMixin`): los mismos que usa el Admin y
  asigna `seed_sgr` -- Funcionario y Verificador ven y editan, solo
  Administrador crea y elimina; Delegado no tiene ninguno. Sin sesión redirige
  al login; con sesión pero sin permiso responde 403.
- Scoping por Delegación (`DelegationScopedQuerysetMixin`): en el listado
  filtra las filas; en la edición hace que una evidencia ajena responda 404.
- Valores escritos: `EvidenceForm` acota el desplegable `activity`.

Particularidades de `Evidence`: su clave primaria es el código (texto), no un
número, y lleva un archivo. `CreateView`/`UpdateView` ya pasan `request.FILES`
al formulario; lo que sí hace falta es `enctype="multipart/form-data"` en el
template.
"""
from posixpath import normpath

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.http import Http404
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView, UpdateView
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from api.permissions import GROUP_API_ADMIN, ApiRolePermission
from organization.models import Employee
from performance.deletion import SoftDeleteView
from performance.files import evidence_file_response
from performance.forms import EvidenceForm
from performance.models import Activity, Evidence
from performance.pagination import SessionPaginationMixin
from performance.registration import PHOTO_FOLDER, scope_operational_records
from performance.scoping import DelegationScopedQuerysetMixin, active_employee, is_unrestricted, scope_queryset_for_user


class LegacyEvidenceFileView(APIView):
    """Conserva los enlaces de adjuntos usados por el CRUD, el Admin y la API."""

    authentication_classes = (JWTAuthentication, SessionAuthentication)
    permission_classes = (IsAuthenticated,)

    def perform_content_negotiation(self, request, force=False):
        # El archivo usa su propio tipo MIME y DRF renderiza los errores en JSON.
        return super().perform_content_negotiation(request, force=True)

    def get(self, request, path):
        if path != normpath(path.replace('\\', '/')).lstrip('/') or path.casefold().startswith(PHOTO_FOLDER):
            raise Http404
        records = Evidence.objects.filter(
            file=path, activity__evidence_mode=Activity.EvidenceMode.LEGACY, activity__deleted_at__isnull=True,
        )
        user = request.user
        if request.auth is not None:
            if not ApiRolePermission().has_permission(request, self):
                raise PermissionDenied
            unrestricted = user.groups.filter(name=GROUP_API_ADMIN).exists()
        else:
            if not user.has_perm('performance.view_evidence'):
                raise PermissionDenied
            unrestricted = is_unrestricted(user)
            records = scope_operational_records(records, user, 'activity__')

        if not unrestricted:
            employee = active_employee(user)
            if employee is None:
                raise Http404
            records = records.filter(activity__employee__delegation_id=employee.delegation_id)

        evidence = records.first()
        if evidence is None:
            raise Http404
        return evidence_file_response(request, evidence.file)


class EvidenceListView(
    PermissionRequiredMixin, DelegationScopedQuerysetMixin,
    SessionPaginationMixin, ListView,
):
    model = Evidence
    template_name = 'performance/evidence_list.html'
    context_object_name = 'evidences'
    permission_required = 'performance.view_evidence'
    delegation_lookup = 'activity__employee__'
    ordering = ('-date', '-pk')

    def get_scoped_queryset(self):
        return scope_operational_records(super().get_scoped_queryset(), self.request.user, 'activity__')

    def get_queryset(self):
        qs = super().get_queryset().select_related('activity', 'activity__employee')
        params = self.request.GET
        if params.get('date_from'):
            qs = qs.filter(date__gte=params['date_from'])
        if params.get('date_to'):
            qs = qs.filter(date__lte=params['date_to'])
        if params.get('employee'):
            qs = qs.filter(activity__employee_id=params['employee'])
        if params.get('review_status'):
            qs = qs.filter(review_status=params['review_status'])
        if params.get('code'):
            qs = qs.filter(code__icontains=params['code'])
        return qs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filter_employees'] = scope_queryset_for_user(
            Employee.objects.order_by('name'), self.request.user, '',
        )
        context['filter_review_statuses'] = Evidence.REVIEW_STATUS_CHOICES
        context['filter_values'] = self.request.GET
        return context


class _EvidenceFormMixin:
    model = Evidence
    form_class = EvidenceForm
    template_name = 'performance/evidence_form.html'
    success_url = reverse_lazy('performance:evidence_list')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs


class EvidenceCreateView(
    PermissionRequiredMixin, _EvidenceFormMixin, SuccessMessageMixin, CreateView,
):
    permission_required = 'performance.add_evidence'
    extra_context = {'page_title': 'Nueva evidencia'}

    def get_success_message(self, cleaned_data):
        return f'Evidencia {self.object.code} registrada.'


class EvidenceUpdateView(
    PermissionRequiredMixin, DelegationScopedQuerysetMixin,
    _EvidenceFormMixin, SuccessMessageMixin, UpdateView,
):
    permission_required = 'performance.change_evidence'
    delegation_lookup = 'activity__employee__'

    def get_scoped_queryset(self):
        legacy = super().get_scoped_queryset().filter(activity__evidence_mode=Activity.EvidenceMode.LEGACY)
        return scope_operational_records(legacy, self.request.user, 'activity__')
    success_message = 'Evidencia actualizada.'
    extra_context = {'page_title': 'Editar evidencia'}


class EvidenceDeleteView(SoftDeleteView):
    """Borrado lógico (`deleted_at`). Eliminar una evidencia elimina también
    su validación, si la tiene (`Evidence._before_soft_delete`, Decisión 26
    punto 2): por eso el botón del listado lo avisa antes de confirmar.

    La clave primaria es el código (texto), así que la ruta usa `<path:pk>`,
    igual que la de edición.
    """
    model = Evidence
    permission_required = 'performance.delete_evidence'
    delegation_lookup = 'activity__employee__'
    success_url = reverse_lazy('performance:evidence_list')
    success_message = 'Evidencia eliminada.'
