// Кадрирование скриншотов: <div class="shot" style="left;top;width" data-crop="x y w h" data-img="shot-02-find10">
// x, y, w, h — прямоугольник в координатах окна 1440×900, в котором делали скриншот (файлы ×2).
// Высота блока считается из ширины, чтобы не искажать пропорции.
(function () {
  function apply() {
    document.querySelectorAll('[data-crop]').forEach((el) => {
      const [x, y, w, h] = el.dataset.crop.split(/\s+/).map(Number);
      const full = el.dataset.full ? el.dataset.full.split(/\s+/).map(Number) : [1440, 900];
      const dw = parseFloat(el.style.width);
      const s = dw / w;
      el.style.height = `${h * s}px`;
      let img = el.querySelector('img');
      if (!img) {
        img = document.createElement('img');
        el.prepend(img);
      }
      img.src = `../assets/${el.dataset.img}.jpg`;
      img.alt = el.dataset.alt || '';
      img.style.width = `${full[0] * s}px`;
      img.style.left = `${-x * s}px`;
      img.style.top = `${-y * s}px`;
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply);
  else apply();
})();
