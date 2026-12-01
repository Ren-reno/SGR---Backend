# SGR · Sistema de Gestión de Resultados

Aplicación web en **Django y SQLite** para registrar actividades de delegaciones municipales, adjuntar evidencias fotográficas y dar seguimiento a su revisión. Proyecto académico basado en el caso de la Municipalidad de La Serena, con una demo local y datos ficticios.

[El problema](#el-problema) · [Demo visual](#demo-visual) · [Perfiles de acceso](#perfiles-de-acceso) · [Mi aporte](#mi-aporte-al-backend) · [Prueba local](#prueba-local)

![Detalle de una actividad aprobada en SGR, con fotos de antes y después, resultado e historial de revisión](docs/assets/demo/actividad-aprobada.png)

*Captura de la aplicación con una actividad ficticia. Las fotos de evidencia se generaron para la demostración.*

## El problema

Cuando cada delegación lleva sus registros por separado, cuesta reunir en un solo lugar qué se hizo, qué evidencia respalda cada actividad y quién la revisó. Si una entrega necesita correcciones, también es difícil reconstruir qué se pidió corregir y cuál fue la decisión final. [Contexto del caso académico](docs/Guia_Proyecto_Software_SGR_Alumnos.md#1-propósito-y-contexto)

SGR reúne la actividad, sus fotos y las decisiones de revisión bajo un mismo código. El funcionario puede consultar su avance y el verificador puede revisar las entregas de su delegación. Una actividad aprobada aporta una sola vez al avance de la meta asociada en ese período.

## Demo visual

El caso de ejemplo es la limpieza de una plaza. El funcionario guarda un borrador, adjunta fotos de **Antes** y **Después** y envía la actividad a revisión.

<details>
<summary>Ver GIF de registro y envío</summary>

![El funcionario guarda un borrador, adjunta dos fotos y envía la actividad a revisión](docs/assets/demo/registro-y-envio.gif)

</details>

El verificador solicita una corrección. El funcionario reemplaza la foto posterior y reenvía la actividad con el mismo código. Al aprobarla, queda el historial de las dos decisiones.

<details>
<summary>Ver GIF de corrección y aprobación</summary>

![El verificador solicita una corrección, el funcionario reenvía y el verificador aprueba](docs/assets/demo/correccion-y-aprobacion.gif)

</details>

<details>
<summary>Ver capturas de inicio de sesión y bandeja de verificación</summary>

![Inicio de sesión de SGR en escritorio](docs/assets/demo/inicio-de-sesion.png)

![Bandeja del verificador con una actividad pendiente de su delegación](docs/assets/demo/bandeja-de-verificacion.png)

</details>

## Perfiles de acceso

| Perfil | Qué puede hacer en esta versión |
| --- | --- |
| **Administrador** | Consulta registros de todas las delegaciones y gestiona actividades, evidencias, validaciones, metas y catálogos. |
| **Funcionario** | Registra sus actividades, adjunta evidencias, las envía a revisión y corrige sus entregas. |
| **Verificador** | Revisa las entregas de su delegación. Puede aprobarlas, rechazarlas o solicitar una corrección. |
| **Delegado** | El perfil está definido. Sus permisos operativos quedan pendientes en esta versión. |

## Mi aporte al backend

- **Registro y revisión de actividades.** Trabajé en el flujo que conecta el borrador, el envío, el historial de decisiones y el reenvío con el mismo código. Las transiciones validan la revisión vigente para evitar que una acción repetida o desactualizada registre otra decisión. [Lógica del flujo](performance/registration.py)
- **Evidencias y permisos.** Integré la validación de fotos y el acceso a las descargas según el usuario y su delegación. Las sesiones sin autorización tampoco pueden abrir las fotos mediante sus enlaces directos. [Registro y fotos](performance/views/registration.py) · [Alcance por delegación](performance/scoping.py)
- **Persistencia y pruebas.** Usé SQLite con el ORM de Django y verifiqué el flujo con pruebas de cambio de estado, permisos y conteo de actividades aprobadas por meta. [Pruebas del flujo](performance/tests_activity_registration.py)

La interfaz usa plantillas de Django, CSS y JavaScript. El repositorio también incluye una API REST con Django REST Framework y JWT. [Colección de la API](docs/api/sgr_api.postman_collection.json) · [Matriz de pruebas](docs/api/matriz_pruebas_apidog.md)

## Prueba local

Los comandos son para **PowerShell** con **Python 3.12** y **Git**.

```powershell
git clone https://github.com/Ren-reno/SGR-Delegaciones-LaSerena.git
cd SGR-Delegaciones-LaSerena
python -m venv .venv
$sgrPython = '.\.venv\Scripts\python.exe'
& $sgrPython -m pip install -r requirements.txt
Copy-Item .env.example .env
& $sgrPython -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Pega la clave generada en `SECRET_KEY` dentro de tu archivo `.env`. Desde la misma terminal, prepara la demo en su propia base SQLite y arranca el servidor.

```powershell
$env:DB_NAME = 'sgr-portafolio.sqlite3'
& $sgrPython manage.py seed_sgr --demo
& $sgrPython manage.py runserver
```

`seed_sgr --demo` aplica las migraciones, carga datos ficticios y prepara al funcionario y al verificador de Norte en la misma delegación. El comando muestra la contraseña inicial de las cuentas de prueba.

| Cuenta de demo | Para qué usarla |
| --- | --- |
| `funcionario_demo` | Registrar, enviar y corregir actividades en [SGR](http://127.0.0.1:8000/). |
| `verificador_norte_demo` | Revisar y aprobar las entregas del funcionario. |
| `verificador_demo` | Comprobar el alcance de otra delegación. |
| `admin_sgr` | Entrar al [panel de Django](http://127.0.0.1:8000/admin/). |

<details>
<summary>Cómo reproducir el circuito completo de revisión</summary>

1. Entra como `funcionario_demo`, abre **Mis actividades → Nueva actividad** y selecciona el período y la meta **Mantención de espacios públicos**. Usa una fecha dentro del período, como el **26/11/2026**. Guarda el borrador, adjunta las imágenes de prueba y envía la actividad. [Foto Antes](docs/assets/demo/evidencia-antes.jpg) · [Primera foto Después](docs/assets/demo/evidencia-despues-inicial.jpg)
2. Entra como `verificador_norte_demo`, abre **Verificación**, busca el código de la actividad y solicita una corrección con una observación.
3. Vuelve a `funcionario_demo`, abre el mismo registro, reemplaza la foto posterior y reenvíalo. Como `verificador_norte_demo`, aprueba la entrega. Al reabrir el registro verás ambas decisiones y la actividad aprobada en el avance de la meta. [Foto Después corregida](docs/assets/demo/evidencia-despues.jpg)

</details>

Detén el servidor con `Ctrl+C` y ejecuta las pruebas desde la misma terminal.

```powershell
& $sgrPython manage.py check
& $sgrPython manage.py test
```

GitHub Actions ejecuta estas comprobaciones y la suite con SQLite en cada pull request y al actualizar `main`. [Ejecuciones de pruebas](https://github.com/Ren-reno/SGR-Delegaciones-LaSerena/actions/workflows/django.yml)

## Documentación técnica

- [Decisiones de diseño y alcance](docs/decisiones.md)
- [Modelo de datos de la entrega](docs/assets/mer_evaluacion_2_django_admin.png)
- [Guía del caso académico](docs/Guia_Proyecto_Software_SGR_Alumnos.md)
