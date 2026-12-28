/* Coach Mike, the project's own mascot: pictures in static/mike, logo in logo.png.
   mascot(mood)   happy, fresh, focus, careful, tired, asleep
   mascot.sport("swim" | "ride" | "run")   in action
   mascot.trio()  all three sports in a row */
window.mascot = (() => {
  const SIZE = {swim: [720, 338], ride: [720, 623], run: [564, 712]};
  const ALT = {happy: "Coach Mike, thumb up", fresh: "Coach Mike cheering with a medal", focus: "Coach Mike, determined", careful: "Coach Mike, one eyebrow raised",
    tired: "Coach Mike, worn out", asleep: "Coach Mike asleep", swim: "Coach Mike swimming", ride: "Coach Mike cycling", run: "Coach Mike running"};
  const img = name => { const [w, h] = SIZE[name] || [600, 571]; return `<img class="mk ${name}" src="mike/${name}.webp" width="${w}" height="${h}" alt="${ALT[name]}">`; };
  const mascot = (mood = "happy") => img(mood);
  mascot.sport = img;
  mascot.trio = () => `<div class="mktrio">${["swim", "ride", "run"].map(img).join("")}</div>`;
  return mascot;
})();
