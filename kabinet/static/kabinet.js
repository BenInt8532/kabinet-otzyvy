// Карточка отзыва: «Скопировать» копирует текущий текст из textarea[data-chernovik];
// «Изменить» снимает запрет правки, ставит фокус и показывает «Сохранить» (форма отправляет текст из поля).
// «Просмотреть все» управляющего: «Выбрать все» нет; Shift+щелчок по галочке отмечает
// диапазон от последней нажатой до текущей - только внутри одного списка ([data-spisok-galochek]); плавающая панель
// [data-panel-vybora] видна, пока отмечена хоть одна галочка. Без JS галочки и форма под списком работают как раньше.
var poslednyayaGalochka = null;

function obnovitPanelVybora() {
  var panel = document.querySelector("[data-panel-vybora]");
  if (!panel) return;
  var n = document.querySelectorAll("[data-galochka]:checked").length;
  var schet = panel.querySelector("[data-vybrano]");
  if (schet) schet.textContent = String(n);
  panel.hidden = n === 0;
}

document.addEventListener("DOMContentLoaded", obnovitPanelVybora);

// на телефоне щелчок по строке «Все отзывы» открывает карточку (строка -
// ссылка, как на компьютере), галочка ставится только в квадратике.

document.addEventListener("click", function (sobytie) {
  var galochka = sobytie.target.closest && sobytie.target.closest("[data-galochka]");
  if (!galochka) return;
  otmetitGalochku(galochka, sobytie.shiftKey);
});

function otmetitGalochku(galochka, shift) {
  if (shift && poslednyayaGalochka && poslednyayaGalochka !== galochka) {
    var spisok = galochka.closest("[data-spisok-galochek]");
    if (spisok && spisok === poslednyayaGalochka.closest("[data-spisok-galochek]")) {
      var vse = Array.prototype.slice.call(spisok.querySelectorAll("[data-galochka]"));
      var a = vse.indexOf(poslednyayaGalochka), b = vse.indexOf(galochka);
      vse.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (g) { g.checked = galochka.checked; });
    }
  }
  poslednyayaGalochka = galochka;
  obnovitPanelVybora();
}

document.addEventListener("click", function (sobytie) {
  var snyat = sobytie.target.closest && sobytie.target.closest("[data-snyat-vybor]");
  if (!snyat) return;
  Array.prototype.forEach.call(document.querySelectorAll("[data-galochka]"), function (g) { g.checked = false; });
  poslednyayaGalochka = null;
  obnovitPanelVybora();
});

// «Опубликовал» при несохранённой правке черновика: отправка останавливается и показывается
// предупреждение [data-ne-sohraneno] - правка не теряется молча. Изменена ли правка - сравнение с исходным текстом поля.
document.addEventListener("submit", function (sobytie) {
  var forma = sobytie.target;
  if (!forma.classList || !forma.classList.contains("forma-dejstvie")) return;
  var pole = document.querySelector("form.forma-chernovika [data-chernovik]");
  if (!pole || pole.hasAttribute("readonly")) return;            // «Изменить» не нажимали - править нечего
  if (pole.value.trim() === pole.defaultValue.trim()) return;      // нажали, но текст тот же
  sobytie.preventDefault();
  var preduprezhdenie = document.querySelector("[data-ne-sohraneno]");
  if (preduprezhdenie) preduprezhdenie.hidden = false;
  pole.focus();
});

// «Опубликовал»: после первой отправки кнопка блокируется - второй клик не уходит на сервер
// (сервер и так сверяет статус по скрытому полю status_bylo)
document.addEventListener("submit", function (sobytie) {
  var forma = sobytie.target;
  if (!forma.classList || !forma.classList.contains("forma-dejstvie")) return;
  var knopki = forma.querySelectorAll("button[type=submit]");
  setTimeout(function () {
    if (sobytie.defaultPrevented) return;      // отправку остановил другой обработчик - кнопку не блокируем
    Array.prototype.forEach.call(knopki, function (k) { k.disabled = true; });
  }, 0);
});

document.addEventListener("click", function (sobytie) {
  var izmenit = sobytie.target.closest("[data-izmenit]");
  if (izmenit) {
    var pole0 = document.querySelector("[data-chernovik]");
    if (!pole0) return;
    pole0.removeAttribute("readonly");
    pole0.focus();
    var sohranit = document.querySelector("[data-sohranit]");
    if (sohranit) sohranit.hidden = false;
    izmenit.hidden = true;
    return;
  }

  var knopka = sobytie.target.closest("[data-kopirovat]");
  if (!knopka) return;
  // у кнопки есть свой контейнер data-otvet (панель управляющего: несколько ответов на странице) - копируем из него;
  // иначе (карточка отзыва) - первое поле на странице
  var kontejner = knopka.closest("[data-otvet]");
  var pole = (kontejner && kontejner.querySelector("[data-chernovik]")) || document.querySelector("[data-chernovik]");
  if (!pole) return;

  function pokazat() {
    var staraya = knopka.dataset.nadpis || knopka.textContent;
    knopka.dataset.nadpis = staraya;
    knopka.textContent = "Скопировано";
    setTimeout(function () { knopka.textContent = staraya; }, 2000);
  }

  function zapasnoj() {
    var bylReadonly = pole.hasAttribute("readonly");
    pole.removeAttribute("readonly");
    pole.select();
    try { document.execCommand("copy"); pokazat(); } catch (e) { /* копирование недоступно */ }
    if (bylReadonly) pole.setAttribute("readonly", "");
    pole.setSelectionRange(0, 0);
  }

  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(pole.value).then(pokazat, zapasnoj);
  } else {
    zapasnoj();
  }
});

// метка шапки «Автор изменил отзыв · 4★ → 2★» ([data-otkryt]) раскрывает блок
// «было / стало» и прокручивает к нему - и при повторном нажатии, когда адрес (#izmenenie) уже тот же
document.addEventListener("click", function (sobytie) {
  var metka = sobytie.target.closest && sobytie.target.closest("[data-otkryt]");
  if (!metka) return;
  var blok = document.getElementById(metka.getAttribute("data-otkryt"));
  if (!blok) return;
  sobytie.preventDefault();
  if (blok.tagName === "DETAILS") blok.open = true;
  blok.scrollIntoView({ behavior: "smooth", block: "start" });
  if (history.replaceState) history.replaceState(null, "", "#" + blok.id);
});

// переключатель «Пациент вышел на связь». Включили - открывается поле «С чем вышел на связь» (CSS),
// фокус в поле. Выключение сохранённой отметки сразу не отправляется - видны подсказка и «Сохранить» (CSS),
// отметка снимается только по кнопке
document.addEventListener("change", function (sobytie) {
  var pereklyuchatel = sobytie.target;
  if (!pereklyuchatel.matches || !pereklyuchatel.matches("[data-svyaz]")) return;
  var forma = pereklyuchatel.form;
  if (pereklyuchatel.checked) {
    var pole = forma && forma.querySelector("textarea");
    if (pole) pole.focus();
  }
});

// переключатель «Только мои ответы» во «Всех отзывах» администратора - список обновляется сразу
// (без JS - кнопкой «Найти» той же формы)
document.addEventListener("change", function (sobytie) {
  var p = sobytie.target;
  if (p.matches && p.matches("[data-otpravit-srazu]") && p.form) p.form.submit();
});

// на телефоне шапка закреплена вверху (stil.css) - её высота в --vysota-shapki, чтобы «липкая» полоса
// периода и якоря вставали под шапкой, а не под неё
function zapomnitVysotuShapki() {
  var shapka = document.querySelector("header.polosa");
  if (shapka) document.documentElement.style.setProperty("--vysota-shapki", shapka.offsetHeight + "px");
}
document.addEventListener("DOMContentLoaded", zapomnitVysotuShapki);
window.addEventListener("resize", zapomnitVysotuShapki);
