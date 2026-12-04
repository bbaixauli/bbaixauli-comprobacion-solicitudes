// Casilla de cabecera que marca o desmarca todas las de su formulario.
document.querySelectorAll("[data-todos]").forEach((todos) => {
  const casillas = [...todos.form.querySelectorAll("input[type=checkbox][name=id]")];
  const actualizar = () => {
    const marcadas = casillas.filter((c) => c.checked).length;
    todos.checked = marcadas > 0 && marcadas === casillas.length;
    todos.indeterminate = marcadas > 0 && marcadas < casillas.length;
  };
  todos.hidden = casillas.length === 0;
  todos.addEventListener("change", () => {
    casillas.forEach((c) => (c.checked = todos.checked));
  });
  casillas.forEach((c) => c.addEventListener("change", actualizar));
  actualizar();
});
