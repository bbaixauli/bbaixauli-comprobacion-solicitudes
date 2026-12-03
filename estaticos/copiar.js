document.querySelectorAll("[data-copiar]").forEach((boton) => {
  boton.addEventListener("click", async () => {
    const campo = document.getElementById(boton.dataset.copiar);
    const aviso = document.getElementById("copiado");
    let copiado = false;
    try {
      await navigator.clipboard.writeText(campo.value);
      copiado = true;
    } catch {
      // Sin HTTPS no existe navigator.clipboard.
      campo.select();
      copiado = document.execCommand("copy");
    }
    aviso.textContent = copiado ? "Copiado" : "No se ha podido copiar: usa Ctrl+C";
  });
});
