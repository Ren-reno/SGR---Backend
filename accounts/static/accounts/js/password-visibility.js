const toggle = document.querySelector('[data-password-toggle]');
const password = toggle && document.getElementById(toggle.getAttribute('aria-controls'));

if (password) {
  toggle.hidden = false;
  toggle.addEventListener('click', () => {
    const show = password.type === 'password';
    password.type = show ? 'text' : 'password';
    toggle.dataset.visible = String(show);
    toggle.setAttribute('aria-label', show ? 'Ocultar contraseña' : 'Mostrar contraseña');
  });
}
