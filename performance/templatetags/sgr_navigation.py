from django import template
from django.urls import reverse


register = template.Library()

ROLE_ORDER = ('Administrador', 'Verificador', 'Funcionario', 'Delegado')
MODULES = (
    ('activity', 'Actividades', 'Consulta y gestiona las actividades registradas.'),
    ('evidence', 'Evidencias', 'Consulta los archivos que respaldan cada actividad.'),
    ('validation', 'Verificación', 'Revisa las evidencias y consulta las decisiones registradas.'),
    ('commitment', 'Compromisos', 'Consulta los compromisos con la comunidad y su estado.'),
)


@register.simple_tag(takes_context=True)
def portal_navigation(context):
    """Usa los permisos de los listados para la portada y el menú lateral."""
    user = context.get('user')
    if not user or not user.is_authenticated:
        return {'role': '', 'modules': []}

    groups = set(user.groups.values_list('name', flat=True))
    if user.is_superuser:
        groups.add('Administrador')
    role = next((name for name in ROLE_ORDER if name in groups), '')

    request = context.get('request')
    match = request.resolver_match if request else None
    current_route = match.url_name if match and match.app_name == 'performance' else ''
    if current_route == 'activity_registration' and context.get('reviewer_screen'):
        current_route = 'validation_list'
    modules = [
        {
            'url': reverse(f'performance:{name}_list'),
            'label': 'Mis actividades' if name == 'activity' and role == 'Funcionario' else label,
            'description': description,
            'active': current_route.startswith(f'{name}_'),
        }
        for name, label, description in MODULES
        if user.has_perm(f'performance.view_{name}')
    ]
    return {'role': role, 'modules': modules}
