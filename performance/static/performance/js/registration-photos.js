document.querySelectorAll('[data-photo-slot]').forEach((slot) => {
  const input = slot.querySelector('[data-photo-input]');
  const preview = slot.querySelector('[data-photo-preview]');
  const empty = slot.querySelector('[data-photo-empty]');
  const picker = slot.querySelector('[data-photo-picker]');
  const filename = slot.querySelector('[data-photo-filename]');
  const savedUrl = preview.getAttribute('src');
  let selectedUrl;

  input.classList.add('photo-native-input');
  input.tabIndex = -1;
  picker.hidden = false;
  picker.textContent = savedUrl ? 'Reemplazar foto' : 'Adjuntar foto';
  picker.addEventListener('click', () => input.click());

  input.addEventListener('change', () => {
    if (selectedUrl) URL.revokeObjectURL(selectedUrl);
    const file = input.files[0];
    selectedUrl = file ? URL.createObjectURL(file) : null;
    const imageUrl = selectedUrl || savedUrl;
    if (imageUrl) preview.src = imageUrl;
    else preview.removeAttribute('src');
    preview.hidden = !imageUrl;
    empty.hidden = Boolean(imageUrl);
    picker.textContent = imageUrl ? 'Reemplazar foto' : 'Adjuntar foto';
    filename.textContent = file?.name || '';
    filename.hidden = !file;
  });
});
