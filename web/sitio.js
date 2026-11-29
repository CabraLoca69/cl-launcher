/* Sitio de cl/ launcher: el mismo ambiente que cl-soluciones.dev, en chico */
const root = document.documentElement;
const quieto = matchMedia('(prefers-reduced-motion: reduce)').matches;
root.classList.add('js');

/* Brillo que sigue al mouse */
addEventListener('pointermove', (e) => {
  root.style.setProperty('--mx', e.clientX + 'px');
  root.style.setProperty('--my', e.clientY + 'px');
}, { passive: true });

/* Aparición al scrollear, escalonada entre hermanos */
const obs = new IntersectionObserver((entradas) => entradas.forEach((e) => {
  if (!e.isIntersecting) return;
  const hermanos = [...e.target.parentElement.children].filter((n) => n.classList.contains('reveal'));
  e.target.style.transitionDelay = Math.max(0, hermanos.indexOf(e.target)) * 0.08 + 's';
  e.target.classList.add('in');
  obs.unobserve(e.target);
}), { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
document.querySelectorAll('.reveal').forEach((el) => (quieto ? el.classList.add('in') : obs.observe(el)));

/* Letras que se mezclan al pasar el mouse.
   Ritmo en milisegundos (más grande = más lento): igual que en cl-soluciones.dev */
const SIGNOS = '!<>-_\\/[]{}=+*^?#01';
const MEZCLA = { cambio: 70, inicio: 120, porLetra: 75 };
document.querySelectorAll('[data-scramble]').forEach((el) => {
  const texto = el.textContent;
  let raf = 0;
  (el.closest('a') || el).addEventListener('pointerenter', () => {
    if (quieto) return;
    cancelAnimationFrame(raf);
    const t0 = performance.now();
    let ultimo = -1;
    const tick = (ahora = t0) => {
      const ms = ahora - t0;
      const paso = Math.floor(ms / MEZCLA.cambio);
      if (paso !== ultimo) {
        ultimo = paso;
        el.textContent = [...texto].map((c, i) => (c === ' ' || ms >= MEZCLA.inicio + i * MEZCLA.porLetra ? c : SIGNOS[(Math.random() * SIGNOS.length) | 0])).join('');
      }
      if (ms < MEZCLA.inicio + texto.length * MEZCLA.porLetra) raf = requestAnimationFrame(tick);
      else el.textContent = texto;
    };
    tick();
  });
});

/* La captura arranca inclinada y se endereza al entrar en pantalla */
const shot = document.getElementById('shot');
if (shot && !quieto) {
  const inclinar = () => {
    const r = shot.getBoundingClientRect();
    const t = Math.min(1, Math.max(0, (r.top - innerHeight * 0.25) / (innerHeight * 0.65)));
    shot.style.setProperty('--tilt', t.toFixed(3));
  };
  addEventListener('scroll', inclinar, { passive: true });
  addEventListener('resize', inclinar);
  inclinar();
}

/* Puntos de fondo: flotan despacio y se corren un poco con el scroll y el mouse */
const lienzo = document.getElementById('dots');
if (lienzo && !quieto) {
  const ctx = lienzo.getContext('2d');
  const COLORES = ['rgba(200,255,61,', 'rgba(168,149,255,', 'rgba(242,241,236,'];
  let puntos = [], ancho = 0, alto = 0, dpr = 1, mx = 0, my = 0;
  const armar = () => {
    dpr = Math.min(devicePixelRatio || 1, 2);
    ancho = innerWidth; alto = innerHeight;
    lienzo.width = ancho * dpr; lienzo.height = alto * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(140, (ancho * alto) / 11000));
    puntos = Array.from({ length: n }, () => ({
      x: Math.random() * ancho, y: Math.random() * alto,
      z: 0.3 + Math.random() * 0.7,                     // profundidad: los cercanos se mueven más
      c: COLORES[Math.random() < 0.55 ? 0 : Math.random() < 0.6 ? 1 : 2],
      a: 0.25 + Math.random() * 0.5, f: Math.random() * Math.PI * 2,
    }));
  };
  addEventListener('pointermove', (e) => { mx = e.clientX / ancho - 0.5; my = e.clientY / alto - 0.5; }, { passive: true });
  addEventListener('resize', armar);
  armar();
  const dibujar = (t) => {
    ctx.clearRect(0, 0, ancho, alto);
    const sy = scrollY;
    for (const p of puntos) {
      p.y -= 0.08 * p.z;
      if (p.y < -10) p.y = alto + 10;
      const x = p.x + mx * 30 * p.z;
      const y = (((p.y - sy * 0.15 * p.z + my * 30 * p.z) % (alto + 20)) + alto + 20) % (alto + 20) - 10;
      const brillo = p.a * (0.6 + 0.4 * Math.sin(t / 900 + p.f));
      ctx.fillStyle = p.c + brillo.toFixed(3) + ')';
      const s = 1 + p.z * 1.4;
      ctx.fillRect(x, y, s, s);
    }
    requestAnimationFrame(dibujar);
  };
  requestAnimationFrame(dibujar);
}
