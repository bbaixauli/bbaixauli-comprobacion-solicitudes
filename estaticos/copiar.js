document.querySelectorAll("[data-copiar]").forEach((boton) => {
  boton.addEventListener("click", async () => {
    const aviso = document.getElementById("copiado");
    const texto = boton.dataset.copiar
      .split(" ")
      .map((id) => document.getElementById(id).value)
      .join("\n\n");
    let copiado = false;
    try {
      await navigator.clipboard.writeText(texto);
      copiado = true;
    } catch {
      // Sin HTTPS no existe navigator.clipboard.
      const campo = document.createElement("textarea");
      campo.value = texto;
      document.body.append(campo);
      campo.select();
      copiado = document.execCommand("copy");
      campo.remove();
    }
    aviso.textContent = copiado ? "Copiado" : "No se ha podido copiar: usa Ctrl+C";
  });
});
