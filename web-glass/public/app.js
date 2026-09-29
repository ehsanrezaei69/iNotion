/* بازیابی بازدیدکنندگانی که HTML قدیمیِ کش‌شده هنوز /static/app.js را می‌خواهد */
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.getRegistrations().then((rs) => {
    rs.forEach((r) => r.unregister());
  }).catch(() => {});
}
location.replace("/");
