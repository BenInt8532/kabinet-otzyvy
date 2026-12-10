/* Переход из шапки к блоку («Требует внимания», «Жалобы») - блок раскрывается.
   Строка ссылок наверху главной управляющего ведёт к части внутри «Требует вашего внимания» - раскрываются и сама
   часть, и все блоки, в которые она вложена; повторное нажатие той же ссылки (адрес не меняется, hashchange не
   приходит) тоже раскрывает и прокручивает. */
(function () {
  function otkryt(id) {
    if (!id) return false;
    try { id = decodeURIComponent(id); } catch (e) { /* кривой %-код - ищем как есть */ }
    var s = document.getElementById(id);     /* не querySelector: якорь «#2026» - не CSS-селектор, бросал SyntaxError */
    if (!s) return false;
    var z = s.querySelector("summary");      /* заголовок блока; его родитель - раскрывающийся список */
    if (z) z.parentNode.open = true;
    for (var p = s.parentNode; p && p !== document; p = p.parentNode) {
      if (p.tagName === "DETAILS") p.open = true;
    }
    s.scrollIntoView();
    return true;
  }
  function poAdresu() { if (location.hash) otkryt(location.hash.slice(1)); }
  window.addEventListener("hashchange", poAdresu);
  document.addEventListener("DOMContentLoaded", poAdresu);
  document.addEventListener("click", function (e) {
    var a = e.target.closest ? e.target.closest('a[href^="#"]') : null;
    if (!a || a.getAttribute("href").length < 2) return;
    if (a.getAttribute("href") === location.hash) {   /* тот же адрес - hashchange не будет */
      if (otkryt(a.getAttribute("href").slice(1))) e.preventDefault();
    }
  });
})();
