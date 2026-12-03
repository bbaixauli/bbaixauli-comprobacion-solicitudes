const selector = document.getElementById("visor-pagina");
const imagen = document.getElementById("visor-imagen");
const error = document.getElementById("visor-error");

function mostrar() {
  const opcion = selector.selectedOptions[0];
  error.hidden = true;
  imagen.hidden = false;
  imagen.src = opcion.dataset.url;
  imagen.alt = `Página ${opcion.value} del documento`;
}

if (selector) {
  selector.addEventListener("change", mostrar);
  imagen.addEventListener("error", () => {
    imagen.hidden = true;
    error.hidden = false;
  });
  document.querySelectorAll("[data-pagina]").forEach((enlace) => {
    enlace.addEventListener("click", () => {
      selector.value = enlace.dataset.pagina;
      if (selector.selectedOptions.length) mostrar();
    });
  });
}
