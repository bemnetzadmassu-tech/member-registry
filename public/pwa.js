let installPrompt;
window.pwaInstallAvailable = false;

window.addEventListener("beforeinstallprompt", event => {
  const buttons = document.querySelectorAll("[data-pwa-install]");
  if (!buttons.length) return;
  event.preventDefault();
  installPrompt = event;
  window.pwaInstallAvailable = true;
  buttons.forEach(button => {
    button.hidden = false;
  });
});

document.addEventListener("click", async event => {
  const target = event.target;
  const button = target instanceof Element
    ? target.closest("[data-pwa-install]")
    : null;
  if (!button || !installPrompt) return;

  const prompt = installPrompt;
  installPrompt = null;
  button.disabled = true;
  try {
    await prompt.prompt();
    await prompt.userChoice;
  } catch (error) {
    console.error("Unable to show the member portal install prompt.", error);
  } finally {
    button.disabled = false;
    button.hidden = true;
    window.pwaInstallAvailable = false;
  }
});

window.addEventListener("load", () => {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/service-worker.js").catch(error => {
    console.error("Unable to register the member portal service worker.", error);
  });
});
