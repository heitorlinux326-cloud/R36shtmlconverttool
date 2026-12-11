// Jogo de exemplo do HTML2R36S: setas movem, Espaço pula, Enter reinicia.
// Usa Canvas 2D, teclado e localStorage (recorde salvo).
(function () {
  var canvas = document.getElementById("gameCanvas");
  var ctx = canvas.getContext("2d");
  var keys = {};
  var player = { x: 80, y: 360, vy: 0, jumping: false };
  var coins = [];
  var score = 0;
  var best = parseInt(localStorage.getItem("best") || "0", 10);
  for (var i = 0; i < 6; i++) coins.push({ x: 140 + i * 85, y: 300, taken: false });

  document.addEventListener("keydown", function (e) {
    keys[e.code] = true;
    if (e.code === "Space" && !player.jumping) {
      player.vy = -11; player.jumping = true;
    }
    if (e.code === "Enter") {
      player.x = 80; score = 0;
      coins.forEach(function (c) { c.taken = false; });
    }
  });
  document.addEventListener("keyup", function (e) { keys[e.code] = false; });

  function frame() {
    if (keys["ArrowLeft"]) player.x -= 4;
    if (keys["ArrowRight"]) player.x += 4;
    if (keys["ArrowUp"] && !player.jumping) { player.vy = -11; player.jumping = true; }
    player.y += player.vy;
    player.vy += 0.6;
    if (player.y >= 360) { player.y = 360; player.vy = 0; player.jumping = false; }
    if (player.x < 10) player.x = 10;
    if (player.x > 600) player.x = 600;

    coins.forEach(function (c) {
      if (!c.taken && Math.abs(player.x - c.x) < 34 && Math.abs(player.y - c.y) < 50) {
        c.taken = true; score += 10;
        if (score > best) { best = score; localStorage.setItem("best", String(best)); }
      }
    });

    ctx.fillStyle = "#182038"; ctx.fillRect(0, 0, 640, 480);
    ctx.fillStyle = "#2e7d32"; ctx.fillRect(0, 400, 640, 80);
    ctx.fillStyle = "#ffd54f";
    coins.forEach(function (c) {
      if (!c.taken) { ctx.beginPath(); ctx.arc(c.x, c.y, 12, 0, Math.PI * 2); ctx.fill(); }
    });
    ctx.fillStyle = "#ef5350"; ctx.fillRect(player.x, player.y, 30, 40);
    ctx.fillStyle = "#ffffff"; ctx.font = "bold 24px sans-serif";
    ctx.fillText("Pontos: " + score + "   Recorde: " + best, 20, 36);
    ctx.font = "18px sans-serif";
    ctx.fillText("Setas: mover   Espaco/A: pular   Enter/Start: reiniciar", 20, 66);
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
