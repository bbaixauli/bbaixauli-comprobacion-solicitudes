// Recarga periódica, salvo con un formulario desplegado: perdería lo que se esté rellenando.
const segundos = Number(document.currentScript.dataset.segundos);
setInterval(() => {
  if (!document.querySelector("details[open]")) location.reload();
}, segundos * 1000);
