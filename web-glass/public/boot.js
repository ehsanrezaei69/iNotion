/* آینوشن — پیش‌بارگذاری تم و مانیفست پیش از رندر.
 * فایل جدا (نه اسکریپت درون‌خطی) تا با CSP «script-src 'self'» سازگار باشد. */
(function () {
  try {
    var t = localStorage.getItem("inotion-theme");
    if (t) document.documentElement.setAttribute("data-theme", t);
    var a = localStorage.getItem("inotion-accent");
    if (a) document.documentElement.setAttribute("data-accent", a);
  } catch (e) {}
  try {
    var link = document.createElement("link");
    link.rel = "manifest";
    link.href = "/manifest.json";
    document.head.appendChild(link);
  } catch (e) {}
})();
