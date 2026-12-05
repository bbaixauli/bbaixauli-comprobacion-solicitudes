// Recarga periódica que se puede pausar (WCAG 2.2.1). No recarga con un formulario desplegado:
// se perdería lo que se esté rellenando.
const script = document.currentScript;
const segundos = Number(script.dataset.segundos);
const clave = `refresco-pausado:${location.pathname}`;
const boton = document.querySelector("[data-pausar]");
let pausado = false;
try {
  pausado = sessionStorage.getItem(clave) === "1";
} catch {
  // Sin almacenamiento de sesión: se recarga siempre, como antes.
}
const pintar = () => {
  if (!boton) return;
  boton.textContent = pausado ? "Reanudar la actualización" : "Pausar la actualización";
  boton.setAttribute("aria-pressed", String(pausado));
};
boton?.addEventListener("click", () => {
  pausado = !pausado;
  try {
    sessionStorage.setItem(clave, pausado ? "1" : "0");
  } catch {}
  pintar();
});
pintar();
setInterval(() => {
  if (!pausado && !document.querySelector("details[open]")) location.reload();
}, segundos * 1000);
