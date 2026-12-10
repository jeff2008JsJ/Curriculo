(() => {
  const key = "proximo-passo.cookie-notice.v1";
  const notice = document.querySelector(".cookie-notice");
  const dismiss = notice.querySelector(".cookie-notice-dismiss");

  try {
    if (localStorage.getItem(key) === "seen") return;
  } catch {}

  notice.hidden = false;
  dismiss.addEventListener("click", () => {
    try {
      localStorage.setItem(key, "seen");
    } catch {}
    const hadFocus = document.activeElement === dismiss;
    notice.hidden = true;
    if (hadFocus) notice.closest("main").focus({ preventScroll: true });
  });
})();
