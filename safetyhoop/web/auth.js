(() => {
  const translations = {
    "机器人安全，始终在线。": "Robot safety. Always connected.",
    "连接感知、风险判定与运动联锁，让每一次操作都有据可查。": "Connect perception, safety decisions and motion interlocks. Keep every action traceable.",
    "安全箍控制台": "Safety Hoop Console", "账户中心": "YOUR ACCOUNT",
    "欢迎回来": "Welcome back", "创建账号": "Create account", "登录控制台": "Sign in",
    "登录后进入你的机器人安全控制台。": "Sign in to your robot safety console.",
    "创建账号，体验四机型模拟控制与操作审计。": "Explore four robot models, simulated controls and audit logs.",
    "登录账号": "Username", "显示名称": "Display name", "密码": "Password", "确认密码": "Confirm password",
    "显示": "Show", "隐藏": "Hide", "还没有账号？": "New to EMBSAFE?", "已有账号？": "Already have an account?",
    "返回登录": "Sign in", "你希望展示的名称": "Your display name",
    "3–32 位小写字母、数字或下划线，以字母开头": "3–32 lowercase letters, numbers or underscores. Start with a letter.",
    "使用 12–128 个字符": "Use 12–128 characters",
    "登录状态保留 7 天，可随时在个人信息中退出。": "Stay signed in for 7 days. Sign out any time from your profile.",
    "账号或密码不正确，或请稍后重试": "Incorrect credentials or temporarily locked. Please try again.",
    "账号须为 3 至 32 位小写字母、数字或下划线，以字母开头": "Use 3–32 lowercase letters, numbers or underscores, starting with a letter.",
    "显示名称须为 1 至 60 个字符": "Display name must contain 1–60 characters.",
    "密码须为 12 至 128 个字符": "Password must contain 12–128 characters.",
    "两次输入的密码不一致": "The passwords do not match.",
    "该账号已被使用，请选择其他账号": "This username is taken. Choose another."
  };
  let language = "zh-CN";
  try { language = localStorage.getItem("embsafe.language") === "en" ? "en" : "zh-CN"; } catch {}
  const text = key => language === "en" ? translations[key] || key : key;
  function render() {
    document.documentElement.lang = language;
    document.querySelectorAll("[data-i18n]").forEach(el => el.textContent = text(el.dataset.i18n));
    const headline = document.querySelector(".brand-copy h1");
    headline.replaceChildren(document.createTextNode(language === "en" ? "Robot safety." : "机器人安全，"),
      document.createElement("br"), document.createTextNode(language === "en" ? "Always connected." : "始终在线。"));
    document.querySelectorAll("[data-placeholder]").forEach(el => el.placeholder = text(el.dataset.placeholder));
    document.querySelectorAll("[data-lang]").forEach(el => el.setAttribute("aria-pressed", String(el.dataset.lang === language)));
    document.title = "EMBSAFE · " + text(document.documentElement.dataset.mode === "register" ? "创建账号" : "欢迎回来");
  }
  document.querySelectorAll("[data-lang]").forEach(button => button.addEventListener("click", () => {
    language = button.dataset.lang;
    try { localStorage.setItem("embsafe.language", language); } catch {}
    render();
  }));
  document.querySelectorAll(".password-toggle").forEach(button => button.addEventListener("click", () => {
    const input = document.querySelector('[name="' + button.dataset.target + '"]');
    input.type = input.type === "password" ? "text" : "password";
    button.dataset.i18n = input.type === "password" ? "显示" : "隐藏";
    button.textContent = text(button.dataset.i18n);
    button.setAttribute("aria-pressed", String(input.type === "text"));
  }));
  if (document.documentElement.dataset.mode === "register") {
    document.querySelector("[name=username]").pattern = "[a-z][a-z0-9_]{2,31}";
    document.querySelector("[name=password]").minLength = 12;
    const confirm = document.querySelector("[name=confirm_password]");
    const password = document.querySelector("[name=password]");
    const validate = () => confirm.setCustomValidity(confirm.value && confirm.value !== password.value ? text("两次输入的密码不一致") : "");
    confirm.addEventListener("input", validate);
    password.addEventListener("input", validate);
  }
  render();
  function particleField(canvas, textField) {
  const panel = textField ? canvas.parentElement : canvas, ctx = canvas.getContext("2d");
  if (!ctx) return;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const space = textField ? panel.querySelector(".particle-space") : null;
  const mask = document.createElement("canvas"), ink = mask.getContext("2d", { willReadFrequently: true });
  if (!ink) return;
  let width = 0, height = 0, frame = 0, lastTime = 0, particles = [], centerY = 0, gradient;
  const pointer = { x: 0, y: 0, active: false };

  function rebuild() {
    width = panel.clientWidth; height = panel.clientHeight;
    const scale = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * scale); canvas.height = Math.round(height * scale);
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    const bounds = panel.getBoundingClientRect(), slot = space?.getBoundingClientRect();
    centerY = slot ? slot.top - bounds.top + slot.height / 2 : height / 2;
    mask.width = Math.round(width); mask.height = Math.round(height);
    ink.font = "800 " + Math.round(width * .146) + "px Arial, sans-serif";
    ink.textAlign = "center"; ink.textBaseline = "middle";
    if (textField) ink.fillText("EMBSAFE", width / 2, centerY);
    const pixels = ink.getImageData(0, 0, mask.width, mask.height).data;
    const step = width < 400 ? 3 : 4;
    particles = [];
    for (let y = 0; y < mask.height; y += step) {
      for (let x = 0; x < mask.width; x += step) {
        if (pixels[(y * mask.width + x) * 4 + 3] > 100) {
          particles.push({ x, y, homeX: x, homeY: y, vx: 0, vy: 0, size: 1.15, ambient: false });
        }
      }
    }
    // Sparse particles extend the interaction across the page and brand panel.
    const spacing = Math.max(36, Math.sqrt(width * height / 650));
    for (let y = 18; y < height; y += spacing) {
      for (let x = 18; x < width; x += spacing) {
        const homeX = x + Math.sin(x * .73 + y) * spacing * .38;
        const homeY = y + Math.cos(y * .51 + x) * spacing * .38;
        particles.push({ x: homeX, y: homeY, homeX, homeY, vx: 0, vy: 0,
          size: 1 + (Math.sin(x + y) + 1) * .45, ambient: true });
      }
    }
    gradient = ctx.createLinearGradient(width * .08, centerY - 30, width * .92, centerY + 30);
    gradient.addColorStop(0, textField ? "#68e0dc" : "#278c9b");
    gradient.addColorStop(.48, textField ? "#8bbfff" : "#527cb7");
    gradient.addColorStop(1, textField ? "#b3a5f3" : "#8d71b9");
    restart();
  }

  function draw(time) {
    const dt = lastTime ? Math.min((time - lastTime) / 16.667, 2) : 1;
    lastTime = time;
    ctx.clearRect(0, 0, width, height);
    const glow = ctx.createRadialGradient(width / 2, centerY, 0, width / 2, centerY, width * .55);
    glow.addColorStop(0, "rgba(85,159,218,.15)"); glow.addColorStop(1, "rgba(85,159,218,0)");
    if (textField) { ctx.fillStyle = glow; ctx.fillRect(0, 0, width, height); }
    const radius = Math.min(150, width * .30);
    let moving = false;
    ctx.fillStyle = gradient;
    for (const p of particles) {
      if (reduced.matches) {
        p.x = p.homeX; p.y = p.homeY; p.vx = p.vy = 0;
      } else {
        let ax = (p.homeX - p.x) * .028, ay = (p.homeY - p.y) * .028;
        const dx = p.x - pointer.x, dy = p.y - pointer.y, distance = Math.hypot(dx, dy);
        if (pointer.active && distance < radius) {
          const force = (1 - distance / radius) ** 2 * 5;
          const angle = distance > .01 ? Math.atan2(dy, dx) : p.homeX + p.homeY;
          ax += Math.cos(angle) * force; ay += Math.sin(angle) * force;
        }
        p.vx = (p.vx + ax * dt) * Math.pow(.82, dt);
        p.vy = (p.vy + ay * dt) * Math.pow(.82, dt);
        p.x += p.vx * dt; p.y += p.vy * dt;
        if (Math.abs(p.vx) + Math.abs(p.vy) > .01 || Math.abs(ax) + Math.abs(ay) > .01) moving = true;
        else if (!pointer.active) { p.x = p.homeX; p.y = p.homeY; p.vx = p.vy = 0; }
      }
      ctx.globalAlpha = p.ambient ? (textField ? .28 : .42) : 1;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2); ctx.fill();
    }
    ctx.globalAlpha = 1;
    frame = moving && !reduced.matches && !document.hidden ? requestAnimationFrame(draw) : 0;
  }
  function restart() {
    cancelAnimationFrame(frame); frame = 0; lastTime = 0;
    if (!document.hidden) frame = requestAnimationFrame(draw);
  }
  function move(event) {
    const bounds = panel.getBoundingClientRect();
    pointer.x = event.clientX - bounds.left; pointer.y = event.clientY - bounds.top;
    pointer.active = true;
    if (!frame) restart();
  }
  function leave() { pointer.active = false; if (!frame) restart(); }
  new ResizeObserver(rebuild).observe(panel);
  const events = textField ? panel : document;
  events.addEventListener("pointermove", move);
  events.addEventListener("pointerdown", move);
  events.addEventListener("pointerleave", leave);
  events.addEventListener("pointercancel", leave);
  events.addEventListener("pointerup", event => { if (event.pointerType !== "mouse") leave(); });
  window.addEventListener("blur", leave);
  window.addEventListener("scroll", leave, { passive: true });
  reduced.addEventListener("change", restart);
  document.addEventListener("visibilitychange", () => { pointer.active = false; restart(); });
  }
  particleField(document.getElementById("auth-background"), false);
  particleField(document.getElementById("auth-field"), true);
})();
