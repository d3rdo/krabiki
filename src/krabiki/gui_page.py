"""Single-page HTML for the local krabiki GUI (no external resources)."""

PAGE = r"""<!doctype html>
<html lang="ru" data-theme="rust">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>krabiki</title>
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
@font-face{font-family:'Epilepsy Sans'; src:url('/font/EpilepsySans.woff2') format('woff2'); font-weight:400; font-display:swap;}
@font-face{font-family:'Epilepsy Sans'; src:url('/font/EpilepsySansBold.woff2') format('woff2'); font-weight:700; font-display:swap;}
@font-face{font-family:'Nosutaru Dot'; src:url('/font/Nosutaru.woff2') format('woff2'); font-display:swap;}
html{font-size:17px}
:root, html[data-theme="neon"]{
  --bg0:#07090d; --bg1:#0d1d2b; --panel-a:#0b1117; --panel-b:#090e13; --line:#17303d;
  --fg:#d7e6ee; --muted:#6b8494; --cyan:#3fe0ff; --green:#5dff9a; --red:#ff5470; --orange:#ff7a3c;
  --input-bg:#060b10; --term-bg:#050a0e; --soft-line:#214253;
  --ticker-bg:#04070a; --ticker-fg:#aef4ff;
  --bar-bg:#12222c; --toast-bg:#0b1a24; --num:#ffe066; --glow-rgb:63,224,255; --accent-soft:#0b2740; --dscale:1;
}
html[data-theme="amber"]{
  --bg0:#0a0908; --bg1:#14110d; --panel-a:#14110d; --panel-b:#100e0a; --line:#3a2e1c;
  --fg:#f2e3c4; --muted:#9a8a6a; --cyan:#ffb000; --green:#a6e22e; --red:#ff5f56; --orange:#ff7a3c;
  --input-bg:#0d0b08; --term-bg:#0b0906; --soft-line:#5a4526;
  --ticker-bg:#0a0806; --ticker-fg:#ffd27a;
  --bar-bg:#2a2216; --toast-bg:#16120c; --num:#ffd166; --glow-rgb:255,176,0; --accent-soft:#2e2408; --dscale:1;
}
html[data-theme="sepia"]{
  --bg0:#12100c; --bg1:#1a1611; --panel-a:#17140f; --panel-b:#13110d; --line:#3a2f20;
  --fg:#efe4cf; --muted:#a99b84; --cyan:#f0b35c; --green:#9fcf6a; --red:#e66a5a; --orange:#d98c3c;
  --input-bg:#100e0a; --term-bg:#0e0c09; --soft-line:#5a4a33;
  --ticker-bg:#100e0a; --ticker-fg:#f3c88a;
  --bar-bg:#2e271c; --toast-bg:#1a160f; --num:#f0d08a; --glow-rgb:240,179,92; --accent-soft:#2e2518; --dscale:1;
}
html[data-theme="matrix"]{
  --bg0:#050806; --bg1:#0b120c; --panel-a:#0b120c; --panel-b:#080f09; --line:#1d3a26;
  --fg:#c9f5d5; --muted:#6e9c7e; --cyan:#4dff88; --green:#4dff88; --red:#ff5f56; --orange:#ffb000;
  --input-bg:#050a07; --term-bg:#040805; --soft-line:#235038;
  --ticker-bg:#030604; --ticker-fg:#a6ffc4;
  --bar-bg:#12261a; --toast-bg:#08120b; --num:#b6ff7a; --glow-rgb:77,255,136; --accent-soft:#0c2a16; --dscale:1;
}
html[data-theme="magenta"]{
  --bg0:#100a10; --bg1:#1a101a; --panel-a:#171017; --panel-b:#130d13; --line:#3a2138;
  --fg:#f3dfef; --muted:#a1849c; --cyan:#ff5fd2; --green:#6bffb0; --red:#ff5470; --orange:#ffd166;
  --input-bg:#120c12; --term-bg:#0e090e; --soft-line:#5a3355;
  --ticker-bg:#0c070c; --ticker-fg:#ffb3ea;
  --bar-bg:#2a1b28; --toast-bg:#1a111a; --num:#ffd166; --glow-rgb:255,95,210; --accent-soft:#2e1028; --dscale:1;
}
html[data-theme="violet"]{
  --bg0:#0e0b14; --bg1:#15111d; --panel-a:#15111d; --panel-b:#110e17; --line:#2f2545;
  --fg:#e8e0f5; --muted:#9285ab; --cyan:#b78cff; --green:#7dffb0; --red:#ff5f7a; --orange:#ffb86c;
  --input-bg:#100c17; --term-bg:#0c0911; --soft-line:#463a66;
  --ticker-bg:#0b0811; --ticker-fg:#cbb0ff;
  --bar-bg:#221a33; --toast-bg:#14101c; --num:#ffd166; --glow-rgb:183,140,255; --accent-soft:#201538; --dscale:1;
}
html[data-theme="rust"]{
  --bg0:#100c0a; --bg1:#1a130f; --panel-a:#17110e; --panel-b:#130e0c; --line:#3d2a22;
  --fg:#f2e4d8; --muted:#a48d7c; --cyan:#ff7a3c; --green:#7ddf8a; --red:#ff5470; --orange:#ffd166;
  --input-bg:#120d0b; --term-bg:#0e0a08; --soft-line:#5a3b2e;
  --ticker-bg:#0c0807; --ticker-fg:#ffb08a;
  --bar-bg:#2b1d16; --toast-bg:#18120f; --num:#ffd166; --glow-rgb:255,122,60; --accent-soft:#2e190f; --dscale:1;
}
html[data-theme="graphite"]{
  --bg0:#0a0a0a; --bg1:#131313; --panel-a:#131313; --panel-b:#0f0f0f; --line:#2e2e2e;
  --fg:#e6e6e6; --muted:#8f8f8f; --cyan:#e8e8e8; --green:#74d68a; --red:#ff5c5c; --orange:#d0a050;
  --input-bg:#0d0d0d; --term-bg:#090909; --soft-line:#454545;
  --ticker-bg:#070707; --ticker-fg:#dcdcdc;
  --bar-bg:#222222; --toast-bg:#151515; --num:#e8e8e8; --glow-rgb:232,232,232; --accent-soft:#262626; --dscale:1;
}
html.light[data-theme="neon"]{
  --bg0:#eef3f7; --bg1:#ffffff; --panel-a:#ffffff; --panel-b:#f3f8fb; --line:#b9cdd9;
  --fg:#10222e; --muted:#506b7a; --cyan:#007fa8; --green:#178a4c; --red:#c02a45; --orange:#c85a20;
  --input-bg:#ffffff; --term-bg:#f1f6f9; --soft-line:#9dbfd0;
  --ticker-bg:#e6f5fb; --ticker-fg:#006e8c;
  --bar-bg:#cfe1ea; --toast-bg:#ffffff; --num:#b8860b; --glow-rgb:0,127,168; --accent-soft:#e6f7fd; --dscale:1;
}
html.light[data-theme="amber"]{
  --bg0:#fbf5e6; --bg1:#fffdf7; --panel-a:#fffdf7; --panel-b:#faf4e4; --line:#d9c7a3;
  --fg:#2a2113; --muted:#7d6c4a; --cyan:#b26a00; --green:#3f7f2a; --red:#b3261e; --orange:#b85c00;
  --input-bg:#fffdf7; --term-bg:#f7f0df; --soft-line:#c2ac82;
  --ticker-bg:#f7ecd0; --ticker-fg:#8a5200;
  --bar-bg:#e6d6ae; --toast-bg:#fffdf7; --num:#8a5200; --glow-rgb:178,106,0; --accent-soft:#f5e3bd; --dscale:1;
}
html.light[data-theme="sepia"]{
  --bg0:#efe8d8; --bg1:#f8f4ea; --panel-a:#f8f4ea; --panel-b:#f1ebdc; --line:#c9b997;
  --fg:#2a2317; --muted:#75664c; --cyan:#a8621a; --green:#4f7a2e; --red:#a83a2a; --orange:#a85e1c;
  --input-bg:#fbf8f0; --term-bg:#f0e9d8; --soft-line:#b6a482;
  --ticker-bg:#eee3cb; --ticker-fg:#8a5216;
  --bar-bg:#d9c9a8; --toast-bg:#faf6ec; --num:#8a5216; --glow-rgb:168,98,26; --accent-soft:#efdfc2; --dscale:1;
}
html.light[data-theme="matrix"]{
  --bg0:#eaf4ec; --bg1:#f6fbf7; --panel-a:#f6fbf7; --panel-b:#eef7f0; --line:#a9cdb4;
  --fg:#10261a; --muted:#4c7159; --cyan:#147a3c; --green:#178a4c; --red:#b3261e; --orange:#a86200;
  --input-bg:#f9fdfa; --term-bg:#e9f2ec; --soft-line:#8fbe9c;
  --ticker-bg:#e0f1e4; --ticker-fg:#0f6b34;
  --bar-bg:#c6e3cf; --toast-bg:#f4fbf6; --num:#0f6b34; --glow-rgb:20,122,60; --accent-soft:#d8efdf; --dscale:1;
}
html.light[data-theme="magenta"]{
  --bg0:#fbeef8; --bg1:#fff7fc; --panel-a:#fff7fc; --panel-b:#faeef7; --line:#d9b3ce;
  --fg:#2a1226; --muted:#7a5672; --cyan:#b81a88; --green:#178a4c; --red:#c02a45; --orange:#a86200;
  --input-bg:#fff9fd; --term-bg:#f7e9f3; --soft-line:#c79cbd;
  --ticker-bg:#f6dff0; --ticker-fg:#961070;
  --bar-bg:#e8cbdf; --toast-bg:#fff5fb; --num:#961070; --glow-rgb:184,26,136; --accent-soft:#f5d4ea; --dscale:1;
}
html.light[data-theme="violet"]{
  --bg0:#f1ecfa; --bg1:#f9f6ff; --panel-a:#f9f6ff; --panel-b:#f2eefb; --line:#c3b3e0;
  --fg:#1d1530; --muted:#635389; --cyan:#5a2fc0; --green:#1f7a4c; --red:#b3264a; --orange:#a86200;
  --input-bg:#fcfaff; --term-bg:#efeaf8; --soft-line:#a793cc;
  --ticker-bg:#ebe2fa; --ticker-fg:#4a25a8;
  --bar-bg:#d6c8ee; --toast-bg:#f8f4ff; --num:#4a25a8; --glow-rgb:90,47,192; --accent-soft:#e4d9fa; --dscale:1;
}
html.light[data-theme="rust"]{
  --bg0:#fbf1e6; --bg1:#fff9f2; --panel-a:#fff9f2; --panel-b:#f9efe4; --line:#d9b99f;
  --fg:#2c1a10; --muted:#7d5f4c; --cyan:#c0521c; --green:#2f7d3f; --red:#b3261e; --orange:#a86200;
  --input-bg:#fffaf4; --term-bg:#f6ebde; --soft-line:#c49e82;
  --ticker-bg:#f6e1cf; --ticker-fg:#9c3f12;
  --bar-bg:#e6cdb7; --toast-bg:#fff7ef; --num:#9c3f12; --glow-rgb:192,82,28; --accent-soft:#f3dcc6; --dscale:1;
}
html.light[data-theme="graphite"]{
  --bg0:#f0f0f0; --bg1:#fafafa; --panel-a:#fafafa; --panel-b:#f3f3f3; --line:#c4c4c4;
  --fg:#1a1a1a; --muted:#6b6b6b; --cyan:#333333; --green:#2e7d32; --red:#b3261e; --orange:#8a6500;
  --input-bg:#ffffff; --term-bg:#efefef; --soft-line:#a8a8a8;
  --ticker-bg:#e6e6e6; --ticker-fg:#222222;
  --bar-bg:#d0d0d0; --toast-bg:#ffffff; --num:#333333; --glow-rgb:51,51,51; --accent-soft:#e2e2e2; --dscale:1;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:radial-gradient(1200px 600px at 50% -10%, var(--bg1) 0%, var(--bg0) 60%) fixed, var(--bg0);
  color:var(--fg); font-size:1rem; padding-bottom:74px; min-height:100vh;
  font-family:'Epilepsy Sans', 'Nosutaru Dot', sans-serif;}
a{color:var(--cyan)}
/* ---- ticker ---- */
#ticker{position:sticky; top:0; z-index:30; width:100%; overflow:hidden; background:var(--ticker-bg);
  border-bottom:1px solid var(--line); margin:0 0 8px;
  height:42px; display:flex; align-items:center;
  box-shadow:0 0 18px rgba(var(--glow-rgb),.28), inset 0 0 22px rgba(var(--glow-rgb),.07);}
html.light #ticker{box-shadow:0 0 10px rgba(var(--glow-rgb),.15), inset 0 0 12px rgba(var(--glow-rgb),.05);}
.ticker-track{display:flex; width:max-content; will-change:transform; animation:ticker calc(85s * var(--dscale)) linear infinite;}
.ticker-track:hover{animation-play-state:paused}
@keyframes ticker{from{transform:translateX(0)} to{transform:translateX(-50%)}}
.ticker-half{display:flex; white-space:nowrap;}
.tk{padding:0 10px; font-size:1rem; letter-spacing:.4px; white-space:nowrap; color:var(--ticker-fg);
  text-shadow:0 0 6px rgba(var(--glow-rgb),.75), 0 0 18px rgba(var(--glow-rgb),.4);}
html.light .tk{text-shadow:none;}
/* ---- wandering crabs: under content, on top of background ---- */
#crabField{position:fixed; left:0; top:0; right:0; bottom:0; z-index:0; pointer-events:none; overflow:hidden;}
.wander{position:absolute; left:0; top:0; will-change:transform;}
.wander .wsprite{position:relative; display:block; will-change:transform;
  filter: drop-shadow(0 0 4px #ff8a3f) drop-shadow(0 0 11px #ff3b2f);}
.wander .wsprite svg{display:block; shape-rendering:crispEdges;}
.wander .wsprite .legs{position:absolute; left:0; top:0;}
.wander .wsprite .legs.l0{animation:legswap0 calc(.24s * var(--dscale)) steps(1) infinite;}
.wander .wsprite .legs.l1{animation:legswap1 calc(.24s * var(--dscale)) steps(1) infinite;}
@keyframes legswap0{0%{opacity:1} 50%{opacity:0} 100%{opacity:1}}
@keyframes legswap1{0%{opacity:0} 50%{opacity:1} 100%{opacity:0}}
/* ---- layout ---- */
header.top{position:relative; z-index:2; max-width:920px; margin:14px auto 0; padding:0 12px;}
.brand{display:flex; align-items:center; flex-wrap:wrap; gap:12px;}
.brand .logo-mark{display:flex; align-items:center; filter:drop-shadow(0 0 6px #ff8a3f) drop-shadow(0 0 18px #ff3b2f);}
.brand .logo-mark svg{display:block; shape-rendering:crispEdges;}
.brand .logo-kao{font-size:1.05rem; color:var(--cyan); letter-spacing:.5px; text-shadow:0 0 8px rgba(var(--glow-rgb),.55);}
html.light .brand .logo-kao{text-shadow:none;}
.brand .logo{font-size:1.45rem; color:var(--fg); letter-spacing:1px;
  text-shadow:0 0 8px rgba(var(--glow-rgb),.7), 0 0 26px rgba(var(--glow-rgb),.35);}
html.light .brand .logo{text-shadow:none;}
.brand .sub{font-size:.78rem; color:var(--muted); letter-spacing:.3px;}
main{position:relative; z-index:2; max-width:920px; margin:12px auto 0; padding:0 12px; display:flex; flex-direction:column; gap:12px;}
section{background:linear-gradient(180deg,var(--panel-a),var(--panel-b)); border:1px solid var(--line); border-radius:12px;
  padding:12px 15px; box-shadow:0 0 0 1px rgba(var(--glow-rgb),.05), 0 0 28px rgba(var(--glow-rgb),.05); text-align:left;}
h2{margin:0 0 8px; font-size:1rem; color:var(--cyan); letter-spacing:.6px; text-align:left;
  text-shadow:0 0 10px rgba(var(--glow-rgb),.55); text-transform:lowercase;}
html.light h2{text-shadow:none;}
h2 .n{color:var(--cyan); opacity:.55; margin-right:8px;}
a.seclink, a.glowlink{color:var(--cyan); text-shadow:0 0 10px rgba(var(--glow-rgb),.55); text-decoration:none; border-bottom:1px dotted rgba(var(--glow-rgb),.55);}
a.seclink:hover, a.glowlink:hover{border-bottom-style:solid;}
html.light a.seclink, html.light a.glowlink{text-shadow:none;}
input[type=text], input[type=password], select{background:var(--input-bg); color:var(--fg); border:1px solid var(--soft-line);
  border-radius:8px; padding:7px 9px; font:inherit; outline:none;}
input[type=text]:focus, input[type=password]:focus, select:focus{border-color:var(--cyan); box-shadow:0 0 10px rgba(var(--glow-rgb),.35);}
button{background:var(--panel-b); color:var(--fg); border:1px solid var(--soft-line); border-radius:8px; padding:7px 13px;
  font:inherit; cursor:pointer; letter-spacing:.3px; transition:box-shadow .15s, border-color .15s;}
button:hover:not(:disabled){border-color:var(--cyan); box-shadow:0 0 12px rgba(var(--glow-rgb),.4);}
button.primary{color:var(--fg); border-color:var(--cyan); background:var(--panel-a);
  text-shadow:0 0 8px rgba(var(--glow-rgb),.8); box-shadow:0 0 14px rgba(var(--glow-rgb),.3);}
html.light button.primary{text-shadow:none; background:var(--accent-soft);}
button.warn{border-color:#8f3348; color:var(--red);}
button:disabled{opacity:.35; cursor:not-allowed;}
.row{display:flex; flex-wrap:wrap; gap:8px; align-items:center; justify-content:flex-start; margin:5px 0;}
.muted{color:var(--muted); font-size:.84rem;}
.desc{color:var(--muted); font-size:.84rem; line-height:1.45; margin:2px 0 6px;}
.ok{color:var(--green);}
.err{color:var(--red);}
#levels.invalid{border-color:var(--red);}
.chips{display:flex; flex-wrap:wrap; gap:6px; margin:4px 0 2px; justify-content:flex-start;}
.chips button{padding:3px 9px; font-size:.8rem; border-color:var(--line); color:var(--muted);}
.chips button.on{border-color:var(--cyan); color:var(--fg); box-shadow:0 0 10px rgba(var(--glow-rgb),.35);}
.mode-list{display:flex; gap:10px; align-items:stretch; flex-wrap:wrap; margin:8px 0 6px;}
.modebtn{flex:1 1 260px; display:flex; align-items:center; text-align:left; padding:10px 12px; line-height:1.3; white-space:normal;}
.modehint{color:var(--muted);}
.modebtn.on{border-color:var(--cyan); box-shadow:0 0 10px rgba(var(--glow-rgb),.35);}
label{font-size:.9rem; color:var(--fg);}
/* ---- terminal windows ---- */
.term{background:var(--term-bg); border:1px solid var(--line); border-radius:8px; padding:10px; overflow:auto;
  max-height:280px; font-size:.82rem; line-height:1.45; white-space:pre-wrap; word-break:break-word; text-align:left;
  font-family:inherit; margin:6px 0 0;}
#diagOut{max-height:420px;}
.term .line{white-space:pre-wrap;}
html:not(.light) .term .line{text-shadow:0 0 6px rgba(var(--glow-rgb),.35), 0 0 14px rgba(var(--glow-rgb),.15);}
.term .key{color:var(--cyan)}
.term .str{color:var(--green)}
.term .num{color:var(--num)}
.term .bool{color:var(--orange)}
.term .null{color:#c026d3}
.term .okc{color:var(--green)}
.term .errc{color:var(--red); text-shadow:0 0 8px rgba(255,84,112,.45)}
.term .line.errline{background:rgba(255,84,112,.07)}
.help{margin-top:8px; text-align:left;}
.hl{color:var(--cyan); text-shadow:0 0 8px rgba(var(--glow-rgb),.55);}
html.light .hl{text-shadow:none;}
/* ---- custom checkboxes: same size as buttons ---- */
input[type=checkbox]{appearance:none; -webkit-appearance:none; width:34px; height:34px; flex:0 0 34px;
  border:1px solid var(--soft-line); border-radius:8px; background:var(--input-bg); cursor:pointer; position:relative;
  margin:0 8px 0 0; transition:box-shadow .15s, border-color .15s, background .15s;}
input[type=checkbox]:hover{border-color:var(--cyan);}
input[type=checkbox]:checked{background:var(--panel-b); border-color:var(--cyan); box-shadow:0 0 10px rgba(var(--glow-rgb),.45);}
input[type=checkbox]:checked::after{content:''; position:absolute; left:10px; top:4px; width:9px; height:18px;
  border:solid var(--cyan); border-width:0 3px 3px 0; transform:rotate(45deg);}
label.chk{display:inline-flex; align-items:center; cursor:pointer; user-select:none;}
/* ---- caffeinate mini-crab ---- */
.caff-row{display:flex; align-items:center; gap:14px; flex-wrap:wrap; justify-content:flex-start; margin-top:8px;}
.crab-mini{position:relative; width:230px; height:46px; border:1px solid var(--line); border-radius:10px;
  overflow:hidden; background:var(--term-bg); flex:0 0 auto;}
.mini-crab{position:absolute; left:0; bottom:2px; will-change:transform;}
.mini-crab svg{display:block; shape-rendering:crispEdges; filter:drop-shadow(0 0 4px #ff8a3f) drop-shadow(0 0 12px #ff3b2f);}
.mini-cup{position:absolute; left:0; bottom:2px; will-change:transform; display:none;}
.mini-cup svg{display:block; shape-rendering:crispEdges; filter:drop-shadow(0 0 3px var(--cyan)) drop-shadow(0 0 9px var(--cyan));}
.crab-mini.drinking .mini-cup{display:block;}
.zzz{position:absolute; right:6px; bottom:4px; width:46px; height:40px; opacity:0; pointer-events:none; overflow:hidden;}
.crab-mini.sleepy .zzz{opacity:1;}
.zzz span{position:absolute; font-weight:700; line-height:1; color:var(--cyan);
  text-shadow:0 0 8px rgba(var(--glow-rgb),.85), 0 0 18px rgba(var(--glow-rgb),.55);}
html.light .zzz span{color:#005f7f; text-shadow:none;}
.zzz .z1{left:0; bottom:0; font-size:10px; animation:zz1 2.4s ease-in-out infinite;}
.zzz .z2{left:13px; bottom:10px; font-size:13px; animation:zz1 2.4s ease-in-out .3s infinite;}
.zzz .z3{left:28px; bottom:21px; font-size:16px; animation:zz1 2.4s ease-in-out .6s infinite;}
@keyframes zz1{0%{opacity:.15; transform:translate(0,0)} 50%{opacity:1; transform:translate(1px,-1px)} 100%{opacity:0; transform:translate(2px,-3px)}}
/* ---- bottom-left controls ---- */
#controls{position:fixed; left:8px; top:52px; z-index:50; display:flex; flex-direction:row; gap:6px; align-items:flex-start;}
#ctrlButtons, #paletteSwatches{display:flex; flex-direction:column; gap:4px; align-items:center;
  background:var(--panel-a); border:1px solid var(--line); border-radius:12px; padding:4px; box-shadow:0 0 14px rgba(var(--glow-rgb),.18);}
.swatch{width:24px; height:24px; padding:0; border-radius:7px; border:2px solid transparent; cursor:pointer;}
.swatch:hover{border-color:var(--muted); box-shadow:none;}
.swatch.active{border-color:var(--fg); box-shadow:0 0 8px rgba(var(--glow-rgb),.6);}
.sq{width:34px; height:34px; padding:0; display:flex; align-items:center; justify-content:center; border-radius:9px;}
.sq svg{display:block; width:20px; height:20px;}
.sq .stopword{font-size:.5rem; font-weight:700; letter-spacing:.3px; line-height:1; padding:0 4px;}
.sq .grp{font-size:.98rem; font-weight:700; line-height:1;}
.sq.active{border-color:var(--cyan); box-shadow:0 0 10px rgba(var(--glow-rgb),.45);}

.sep{width:22px; height:1px; background:var(--line); margin:2px 0;}
/* ---- motion-off: freeze everything ---- */
html.motion-off *, html.motion-off *::before, html.motion-off *::after{animation-play-state:paused !important; transition:none !important;}
/* ---- status bar ---- */
#statusbar{position:fixed; left:0; right:0; bottom:0; z-index:40; background:var(--panel-a); border-top:1px solid var(--line);
  box-shadow:0 0 18px rgba(var(--glow-rgb),.2); font-size:.85rem; padding:8px 16px; display:flex; gap:14px; align-items:center;}
#stateBadge{color:var(--cyan); min-width:110px;}
html:not(.light) #stateBadge{text-shadow:0 0 8px rgba(var(--glow-rgb),.7);}
#bar{flex:1; height:10px; background:var(--bar-bg); border-radius:5px; overflow:hidden; min-width:120px;}
#barfill{height:100%; width:0%; background:linear-gradient(90deg,var(--cyan),var(--green)); box-shadow:0 0 12px rgba(var(--glow-rgb),.8); transition:width .5s;}
#bartext{font-variant-numeric:tabular-nums; white-space:nowrap; color:var(--fg);}
/* ---- toasts & modal ---- */
#toasts{position:fixed; right:16px; bottom:100px; z-index:60; display:flex; flex-direction:column; gap:8px; align-items:flex-end;}
.toast{background:var(--toast-bg); border:1px solid var(--cyan); color:var(--fg); padding:10px 14px; border-radius:10px;
  box-shadow:0 0 18px rgba(var(--glow-rgb),.35); max-width:420px; font-size:.85rem; animation:tin .2s ease-out;}
.toast.err{border-color:var(--red); box-shadow:0 0 18px rgba(255,84,112,.45); color:var(--red);}
.toast.ok{border-color:var(--green); box-shadow:0 0 18px rgba(93,255,154,.35);}
.toast.out{opacity:0; transition:opacity .4s;}
@keyframes tin{from{transform:translateY(8px); opacity:0} to{transform:none; opacity:1}}
#overlay{position:fixed; inset:0; z-index:70; background:rgba(2,6,10,.72); backdrop-filter:blur(4px);
  display:flex; align-items:center; justify-content:center;}
#overlay.hidden{display:none}
.modal{background:var(--panel-a); border:1px solid var(--cyan); border-radius:14px; padding:18px 20px; width:min(560px, 92vw);
  box-shadow:0 0 40px rgba(var(--glow-rgb),.35); }
.modal h3{margin:0 0 10px; color:var(--cyan); font-size:1rem; text-transform:lowercase;}
.modal-body{white-space:pre-wrap; font-size:.85rem; color:var(--fg); line-height:1.5;}
.modal-body input[type=text]{width:100%; margin-top:8px;}
.modal-row{display:flex; justify-content:flex-end; gap:8px; margin-top:14px;}
.hidden{display:none !important;}
.depstat{margin:4px 0 6px; font-size:.88rem; color:var(--muted);}
.depstat.ok{color:var(--green);}
.depstat.err{color:var(--red);}
.deplist{display:flex; flex-direction:column; gap:3px; margin:4px 0 6px; font-size:.8rem; color:var(--muted);}
.deplist .dep{display:flex; gap:8px; align-items:baseline;}
.deplist .dep .okc{color:var(--green);} .deplist .dep .errc{color:var(--red);}
.deplist label.chk{font-size:.8rem; align-items:flex-start;}
.deplist input[type=checkbox]{width:18px; height:18px; flex:0 0 18px; border-radius:4px; margin-top:1px;}
.deplist input[type=checkbox]:checked::after{left:5px; top:2px; width:5px; height:9px; border-width:0 2px 2px 0;}
.deplist .dim{opacity:.45;}
.deplist input[type=checkbox]:disabled{opacity:.35; cursor:not-allowed;}
.deplist label.chk.disabled{opacity:.6; cursor:not-allowed;}
.deplist label.chk.disabled .sz{opacity:.7;}
.deplist .sz{color:var(--num); font-weight:700; text-shadow:0 0 8px rgba(var(--glow-rgb),.7); margin:0 2px;}
button.appear{animation:appear .28s ease-out;}
@keyframes appear{from{opacity:0; transform:translateX(-10px) scale(.96)} to{opacity:1; transform:none}}
.foot{display:flex; align-items:center; gap:14px; justify-content:space-between; flex-wrap:wrap;
  margin:4px 0 0; padding:10px 14px; color:var(--muted); font-size:.78rem;}
.foot-links{display:flex; gap:16px; align-items:center; flex-wrap:wrap;}
.flink{display:inline-flex; align-items:center; gap:6px; color:var(--muted); text-decoration:none; border-bottom:1px dotted transparent;}
.flink:hover{color:var(--cyan); border-color:var(--cyan);}
.f-ico{display:inline-flex; align-items:center;}
.f-ico svg{display:block; shape-rendering:crispEdges;}
/* ---- мини-игра «крабик-бегунок»: внизу страницы, без секции, на пустом фоне ---- */
#gameZone{position:relative; width:100%; margin:16px 0 0; padding:0;}
#gameZone canvas{display:block; width:100%; height:160px; background:transparent; border:none; outline:none; cursor:pointer;}
#gameHud{position:absolute; top:6px; right:16px; display:flex; gap:14px; font-size:.82rem; color:var(--muted);
  letter-spacing:.4px; pointer-events:none; text-shadow:0 0 8px rgba(var(--glow-rgb),.35);}
</style>
</head>
<body>
<div id="ticker"><div class="ticker-track" id="tickerTrack"></div></div>
<div id="crabField"></div>

<header class="top">
  <div class="brand">
    <span class="logo-mark" id="logoMark"></span>
    <span class="logo">krabiki</span>
    <span class="logo-kao">☆*:.｡.o(≧▽≦)o.｡.:*☆</span>
  </div>
</header>

<main>

  <section id="secPrivacy">
    <h2>krabikiについて</h2>
    <p class="desc">krabiki работает локально: никакой телеметрии, аналитики, отпечатков, трекеров и cookies. в браузере хранятся только настройки интерфейса (тема, палитра, скорость, шрифт, масштаб, движение). наружу, кроме официального api wanikani (api.wanikani.com) и только по вашей команде, ничего не уходит; кнопка «установить недостающее» скачивает httpx&gt;=0.27,&lt;1 с pypi, а ссылки внизу страницы открываются только по клику.</p>
    <p class="desc">локально лежат: токен (~/.config/wanikani-ru/rw.token, права 600), учёт поставленного krabiki (krabiki-installed.json рядом с токеном, права 600 — какие зависимости/python поставил krabiki, без личных данных), журнал и планы импорта (journal/, права 600), снимки аккаунта (snapshots/, файлы 600, каталог 700 — там ваши синонимы и личные заметки). в git всё это не попадает.</p>
    <p class="desc"><span class="hl">после использования отзовите personal api token</span>: wanikani → settings → api tokens → <a class="glowlink" href="https://www.wanikani.com/settings/personal_access_tokens" target="_blank" rel="noopener noreferrer">revoke</a>. удалить файл токена и остальные локальные данные можно в разделе <a class="seclink" href="#secUninstall">06 «самоуничтожение»</a>.</p>
  </section>

  <section id="secDeps">
    <h2><span class="n">00</span>зависимости</h2>
    <p class="desc">проверка окружения, в котором запущен krabiki: python ≥ 3.12, httpx (нужен для запросов к api wanikani), pip, caffeinate (macos), датасет, файлы gui и доступность каталога журнала. если чего-то не хватает — «установить недостающее» поставит это через pip (скачивание с pypi только по нажатию).</p>
    <div class="depstat" id="depStatus">проверяю…</div>
    <div class="deplist" id="depList"></div>
    <div class="row">
      <button id="depsBtn">проверить снова</button>
      <button id="depsInstall" class="primary" disabled>установить недостающее</button>
    </div>
  </section>

  <section>
    <h2><span class="n">01</span>токен wanikani</h2>
    <p class="desc">personal api token нужен, чтобы читать ваш аккаунт и записывать синонимы через официальный api wanikani v2. создать его можно в wanikani: <span class="hl">profile picture → settings → api tokens → generate new token</span>, права — <span class="hl">study_materials:create, study_materials:update</span> (можно выдать только их), разрешение на чтение получают все выпущенные токены по умолчанию. токен хранится локально в файле с правами 600 и никогда не показывается после сохранения; наружу, кроме api.wanikani.com, ничего не уходит. <span class="hl">после импорта (или когда krabiki больше не нужен) токен лучше отозвать</span> в wanikani: settings → api tokens → revoke — инструменту он больше не понадобится (подробнее в разделе <a class="seclink" href="#secPrivacy">«krabikiについて»</a>).</p>
    <div class="row">
      <input id="token" type="password" placeholder="personal api token" autocomplete="off" size="42">
      <button id="saveToken" class="primary">сохранить токен</button>
      <span id="tokenState" class="muted">…</span>
    </div>
  </section>

  <section>
    <h2><span class="n">02</span>проверка аккаунта</h2>
    <p class="desc">один запрос get /user: проверяет подписку и определяет, какие уровни доступны для импорта. без активной подписки импорт откажется что-либо писать; предметы выше max_level будут автоматически пропущены.</p>
    <div class="row">
      <button id="checkBtn">проверить (get /user)</button>
      <span id="checkOut" class="muted"></span>
    </div>
  </section>

  <section>
    <h2><span class="n">03</span>план импорта (dry-run)</h2>
    <p class="desc">dry-run — программа только читает аккаунт (get) и строит план: сколько записей будет обновлено (put) или создано (post), сколько пропустится и сколько времени это займёт. <span class="hl">на этом этапе в wanikani ничего не записывается</span>. личные заметки и оригинальные значения wanikani не меняются.</p>
    <div class="mode-list">
      <button class="modebtn on" data-mode="replace"><span class="mlbl">replace <span class="modehint">(заменить все пользовательские синонимы)</span></span></button>
      <button class="modebtn" data-mode="merge"><span class="mlbl">merge <span class="modehint">(добавить только недостающие русские синонимы, а существующие оставить)</span></span></button>
    </div>
    <div class="chips" id="levelChips">
      <button data-lv="" class="on">все уровни</button>
      <button data-lv="1-10">1–10</button>
      <button data-lv="11-20">11–20</button>
      <button data-lv="21-30">21–30</button>
      <button data-lv="31-40">31–40</button>
      <button data-lv="41-50">41–50</button>
      <button data-lv="51-60">51–60</button>
      <button data-lv="__custom__">свой вариант</button>
    </div>
    <div class="row hidden" id="customLvRow">
      <input id="levels" type="text" placeholder="например 1-10,15" size="20">
      <span id="levelsErr" class="err hidden"></span>
    </div>
    <div class="row">
      <button id="dryBtn" class="primary">построить план (dry-run) для всех уровней</button>
      <span id="dryOut" class="muted"></span>
    </div>
    <div id="planOut" class="term hidden"></div>
  </section>

  <section>
    <h2><span class="n">04</span>импорт</h2>
    <p class="desc">применяет последний построенный план (dry-run) со скоростью ~48 запросов в минуту (поскольку лимит wanikani — 60), прогресс и оставшееся время видны внизу экрана. <span class="hl">во время импорта не редактируйте синонимы и заметки в wanikani, но ревью делать можно</span>. если импорт прервался (incomplete / interrupted / aborted), кнопка «импортировать» для этого же плана продолжит его (resume), не начиная заново. пауза останавливает воркер между записями, продолжить — возобновляет; проверить результат — перепроверяет применённое одной полной выборкой get; откатить — возвращает синонимы к состоянию до импорта (заметки не трогает).</p>
    <div class="row">
      <button id="applyBtn" class="primary" disabled>импортировать</button>
      <button id="pauseBtn" disabled>пауза</button>
      <button id="contBtn" disabled>продолжить</button>
      <button id="verifyBtn" disabled>проверить результат</button>
      <button id="rollbackBtn" class="warn" disabled>откатить…</button>
    </div>
    <div class="caff-row" id="caffRow">
      <label class="chk"><input id="keepAwake" type="checkbox" checked>не давать компьютеру уснуть (caffeinate)</label>
      <div class="crab-mini" id="crabMini">
        <div class="mini-crab" id="miniCrab"></div>
        <div class="mini-cup" id="miniCup"></div>
        <div class="zzz" id="zzz"><span class="z1">Z</span><span class="z2">Z</span><span class="z3">Z</span></div>
      </div>
    </div>
    <p class="desc help" id="caffHelp"><b>caffeinate</b> — стандартная утилита macos, которая не даёт компьютеру заснуть, пока идёт длинная операция. импорт занимает около трёх часов; если mac уснёт, процесс встанет до пробуждения (а с ним и запись). по умолчанию caffeinate включён.</p>
    <p class="desc help hidden" id="caffOther">caffeinate доступен только в macos. на windows удержание сна работает через setthreadexecutionstate, на linux — через systemd-inhibit (если есть).</p>
    <div id="runOut" class="term hidden"></div>
  </section>

  <section>
    <h2><span class="n">05</span>диагностика</h2>
    <p class="desc">состояние инструмента в одном отчёте: токен и права доступа, подписка, версия и целостность датасета, история импортов, живой прогресс последнего запуска и результат последнего verify. проверка аккаунта (get /user) идёт только по кнопке «проверить» в разделе 02 — в фоне диагностика в сеть не ходит; отчёт обновляется сам каждые 2.5 с, пока вкладка видима. сверху — краткая сводка со статусами [ ok ] / [ .. ] / [ !! ] (включая last run), ниже — полный json. фильтр «errors only» помогает быстро найти проблемные записи</p>
    <div class="row">
      <label class="chk"><input id="errOnly" type="checkbox">errors only</label>
    </div>
    <div id="diagOut" class="term"></div>
  </section>

  <section id="secUninstall">
    <h2><span class="n">06</span>самоуничтожение</h2>
    <p class="desc">кажется, есть японский принцип типа «после себя оставить по максимуму ничего»… krabiki его придерживаются, поэтому готовы удалить то, что поставили на этот компьютер сами. то, что стояло до krabiki (python, чужие зависимости), помечено серым и не удаляется. отметь, что снести. после удаления папки проекта сервер остановится.</p>
    <div class="deplist" id="uninstallList"></div>
    <div class="row">
      <button id="uninstallRefresh">пересчитать</button>
      <button id="uninstallBtn" class="warn">самоуничтожиться…</button>
      <button id="uninstallBtn2" class="warn hidden">точно самоуничтожиться…</button>
      <button id="uninstallBtn3" class="warn hidden">всё пока...</button>
    </div>
  </section>

  <footer class="foot">
    <span>krabiki contributors</span>
    <span class="foot-links">
      <a class="flink" href="https://github.com/d3rdo/krabiki" target="_blank" rel="noopener noreferrer" title="github: krabiki">
        <span class="f-ico" id="icoCrab"></span>krabiki source code
      </a>
      <a class="flink" href="https://t.me/cho0ooooo" target="_blank" rel="noopener noreferrer" title="telegram: t.me/cho0ooooo">
        <span class="f-ico" id="icoTg"></span>t.me/cho0ooooo
      </a>
      <a class="flink" href="https://github.com/d3rdo/harukani" target="_blank" rel="noopener noreferrer" title="harukani">春カニ native wk client for android</a>
    </span>
    <span>at least it works on my mac lol</span>
  </footer>

</main>

<div id="gameZone">
  <div id="gameHud"><span id="gameScore">счёт 0</span><span id="gameBest">рекорд 0</span></div>
  <canvas id="gameCanvas" tabindex="0" aria-label="мини-игра крабик-бегунок"></canvas>
</div>

<div id="controls">
  <div id="ctrlButtons">
    <button class="sq" id="btnMotion" title="пауза (остановить движение)"></button>
    <span class="sep"></span>
    <button class="sq" id="btnMinus" title="медленнее"></button>
    <button class="sq" id="btnPlus" title="быстрее"></button>
    <span class="sep"></span>
    <button class="sq" id="btnGuiMinus" title="меньше интерфейс"></button>
    <button class="sq" id="btnGuiPlus" title="больше интерфейс"></button>
    <span class="sep"></span>
    <button class="sq" id="btnFontMinus" title="меньше шрифт"><span class="grp">a−</span></button>
    <button class="sq" id="btnFontPlus" title="больше шрифт"><span class="grp">a+</span></button>
    <span class="sep"></span>
    <button class="sq" id="btnDark" title="тёмная тема"></button>
    <button class="sq" id="btnLight" title="светлая тема"></button>
  </div>
  <div id="paletteSwatches" title="палитра"></div>
</div>

<div id="statusbar">
  <span id="stateBadge">idle</span>
  <div id="bar"><div id="barfill"></div></div>
  <span id="bartext">—</span>
</div>

<div id="toasts"></div>
<div id="overlay" class="hidden"><div class="modal" id="modalBox"></div></div>

<script>
const SESSION = "__SESSION__";
const $ = (id) => document.getElementById(id);
async function api(path, method, body) {
  const opts = { method: method || 'GET', headers: { 'X-Krabiki-Token': SESSION } };
  if (body !== undefined && body !== null) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok) throw new Error(data.error || ('HTTP ' + r.status));
  return data;
}
/* ---------- ui: toasts & modal ---------- */
function toast(msg, kind) {
  const t = document.createElement('div');
  t.className = 'toast ' + (kind || 'ok');
  t.textContent = msg;
  $('toasts').appendChild(t);
  setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 450); }, 4200);
}
function uiModal(build) {
  return new Promise((resolve) => {
    const box = $('modalBox');
    box.innerHTML = '';
    const close = (val) => { $('overlay').classList.add('hidden'); resolve(val); };
    build(box, close);
    $('overlay').classList.remove('hidden');
  });
}
function uiConfirm(title, bodyText) {
  return uiModal((box, close) => {
    const h = document.createElement('h3'); h.textContent = title; box.appendChild(h);
    const b = document.createElement('div'); b.className = 'modal-body'; b.textContent = bodyText; box.appendChild(b);
    const row = document.createElement('div'); row.className = 'modal-row';
    const no = document.createElement('button'); no.textContent = 'отмена'; no.onclick = () => close(false);
    const yes = document.createElement('button'); yes.textContent = 'ок'; yes.className = 'primary'; yes.onclick = () => close(true);
    row.appendChild(no); row.appendChild(yes); box.appendChild(row);
  });
}
function uiPrompt(title, bodyText, placeholder) {
  return uiModal((box, close) => {
    const h = document.createElement('h3'); h.textContent = title; box.appendChild(h);
    const b = document.createElement('div'); b.className = 'modal-body'; b.textContent = bodyText; box.appendChild(b);
    const inp = document.createElement('input'); inp.type = 'text'; inp.placeholder = placeholder || '';
    box.appendChild(inp);
    const row = document.createElement('div'); row.className = 'modal-row';
    const no = document.createElement('button'); no.textContent = 'отмена'; no.onclick = () => close(null);
    const ok = document.createElement('button'); ok.textContent = 'ок'; ok.className = 'primary'; ok.onclick = () => close(inp.value);
    row.appendChild(no); row.appendChild(ok); box.appendChild(row);
    setTimeout(() => inp.focus(), 20);
  });
}
/* ---------- syntax highlight ---------- */
function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
function hlJson(text) {
  return esc(text).replace(/("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g, (m) => {
    let cls = 'num';
    if (/^"/.test(m)) cls = /:$/.test(m) ? 'key' : 'str';
    else if (/true|false/.test(m)) cls = 'bool';
    else if (/null/.test(m)) cls = 'null';
    return '<span class="' + cls + '">' + m + '</span>';
  });
}
function showJson(el, obj) {
  el.classList.remove('hidden');
  el.innerHTML = '';
  const lines = JSON.stringify(obj, null, 2).split('\n');
  for (const ln of lines) {
    const d = document.createElement('div');
    d.className = 'line';
    d.innerHTML = hlJson(ln) || '&nbsp;';
    el.appendChild(d);
  }
}
/* ---------- pixel SVG helpers ---------- */
function pixSVG(art, cell, color) {
  cell = cell || 3;
  const cols = art[0].length, rows = art.length;
  let r = '';
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    if (art[y][x] !== '.') r += '<rect x="' + x + '" y="' + y + '" width="1" height="1"/>';
  }
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + cols + ' ' + rows + '" width="' + (cols * cell) +
    '" height="' + (rows * cell) + '" fill="' + (color || 'currentColor') + '" shape-rendering="crispEdges">' + r + '</svg>';
}
function crabSVG(model, cell) {
  cell = cell || 4;
  const cols = model[0].length, rows = model.length;
  let body = '', eyes = '';
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    const ch = model[y][x];
    if (ch === '#') body += '<rect x="' + x + '" y="' + y + '" width="1" height="1"/>';
    else if (ch === 'o') eyes += '<rect x="' + x + '" y="' + y + '" width="1" height="1"/>';
  }
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + cols + ' ' + rows + '" width="' + (cols * cell) +
    '" height="' + (rows * cell) + '" shape-rendering="crispEdges"><g fill="#ff5a3c">' + body +
    '</g><g fill="#160609">' + eyes + '</g></svg>';
}
function artToSVG(art, cell) {
  cell = cell || 3;
  const cols = art[0].length, rows = art.length;
  const g = { crab: '', eyes: '', cup: '', coffee: '', straw: '' };
  for (let y = 0; y < rows; y++) for (let x = 0; x < cols; x++) {
    const ch = art[y][x];
    const r = '<rect x="' + x + '" y="' + y + '" width="1" height="1"/>';
    if (ch === '#') g.crab += r;
    else if (ch === 'o') g.eyes += r;
    else if (ch === 'c') g.cup += r;
    else if (ch === 'd') g.coffee += r;
    else if (ch === 's') g.straw += r;
  }
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + cols + ' ' + rows + '" width="' + (cols * cell) +
    '" height="' + (rows * cell) + '" shape-rendering="crispEdges">' +
    '<g fill="#ff5a3c">' + g.crab + '</g><g fill="#160609">' + g.eyes + '</g>' +
    '<g fill="var(--fg,#d7e6ee)">' + g.cup + '</g><g fill="#8a5a2b">' + g.coffee + '</g>' +
    '<g fill="var(--cyan,#3fe0ff)">' + g.straw + '</g></svg>';
}
/* ---------- crab models (pixel art) ---------- */
const CRAB_MODELS = [
  [ // classic
    "..#.........#..",
    ".###.......###.",
    "..###.....###..",
    "..###########..",
    ".#############.",
    ".#oo#.###.#oo#.",
    "..###########..",
    ".#.#.#.#.#.#.#.",
    "#..#..#..#..#.#"
  ],
  [ // claws raised
    ".##.........##.",
    "####.......####",
    ".###.......###.",
    "..###########..",
    ".#############.",
    ".#oo#.###.#oo#.",
    "..###########..",
    ".#.#.#.#.#.#.#.",
    "#..#..#..#..#.#"
  ],
  [ // small baby crab
    ".#.......#.",
    "###.....###",
    ".#########.",
    "###########",
    "#oo#####oo#",
    ".#########.",
    "#.#.#.#.#.#"
  ],
  [ // wide crab
    "..#.......#..",
    ".###.....###.",
    "..#########..",
    ".###########.",
    "##oo#####oo##",
    "..#########..",
    ".#.#.#.#.#.#."
  ],
  [ // big crab
    ".##...........##.",
    "####.........####",
    ".###.........###.",
    "..#############..",
    ".###############.",
    ".##oo###.###oo##.",
    "..#############..",
    ".#.#.#.#.#.#.#.#.",
    "#..#..#...#..#..#"
  ]
];
const LOGO_ART = [  // reference krabiki crab (19x10)
  "..#.............#..",
  ".###...........###.",
  "#####.........#####",
  ".####.........####.",
  "..###############..",
  ".#################.",
  ".##ooo###.###ooo##.",
  "..###############..",
  ".#.#.#.#.#.#.#.#.#.",
  "#..#..#...#..#..#.#"
];
function crabPartSVG(model, cell, y0, y1, rows) {
  cell = cell || 4;
  const cols = model[0].length, total = model.length;
  let body = '', eyes = '';
  for (let y = y0; y < y1; y++) for (let x = 0; x < cols; x++) {
    const ch = model[y][x];
    const r = '<rect x="' + x + '" y="' + y + '" width="1" height="1"/>';
    if (ch === '#') body += r; else if (ch === 'o') eyes += r;
  }
  return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + cols + ' ' + total + '" width="' + (cols * cell) +
    '" height="' + (total * cell) + '" shape-rendering="crispEdges"><g fill="#ff5a3c">' + body +
    '</g><g fill="#160609">' + eyes + '</g></svg>';
}
function crabAltLegs(model) {
  return model.map((row, i) => (i >= model.length - 2) ? row.slice(1) + row.slice(0, 1) : row);
}
const CUP_ART = [  // square pixel coffee cup with a straw
  "..........",
  "....s.....",
  "...s......",
  "..scccccc.",
  "..cdddddc.",
  "..cdddddcc",
  "..cdddddcc",
  "..ccccccc.",
  "..ccccccc."
];
/* ---------- ticker ---------- */
const KAOMOJI = [
  "¯\\_(ツ)_/¯", "٩(◕‿◕｡)۶", "☆*:.｡.o(≧▽≦)o.｡.:*☆", "。.:☆*:･'(⌒―⌒*))", "(ﾉ◕ヮ◕)ﾉ*:･ﾟ✧",
  "( •̀ ω •́ )✧", "ヽ(•‿•)ノ", "ʕ•ᴥ•ʔ", "(づ｡◕‿‿◕｡)づ", "＼(￣▽￣)／", "ヾ(≧▽≦*)o",
  "(⌐■_■)", "ᕕ( ᐛ )ᕗ", "ʕっ•ᴥ•ʔっ", "(◕‿◕✿)", "~(˘▾˘~)"
];
let samples = [], info = [];
function buildTicker() {
  const track = $('tickerTrack');
  track.innerHTML = '';
  const tokens = ['krabiki'];
  const n = Math.max(samples.length, 1);
  let ii = 0, ki = 0;
  for (let i = 0; i < n; i++) {
    if (samples[i]) tokens.push(samples[i]);
    if (i % 3 === 2) tokens.push(KAOMOJI[ki++ % KAOMOJI.length]);
    if (i % 5 === 4 && info.length) tokens.push(info[ii++ % info.length]);
  }
  const half = document.createElement('div'); half.className = 'ticker-half';
  tokens.forEach((txt) => {
    const sp = document.createElement('span');
    sp.className = 'tk';
    sp.textContent = String(txt).toLowerCase();
    half.appendChild(sp);
  });
  track.appendChild(half);
  track.appendChild(half.cloneNode(true));
}
async function initTicker() {
  try { const r = await api('/api/ticker'); samples = r.items || []; info = r.info || []; } catch (e) {}
  buildTicker();
}
/* ---------- wandering crabs (under content, fixed to viewport) ---------- */
let motionOff = false;
let speedIdx = 2;
const SPEEDS = [0.25, 0.5, 1, 1.5, 2];
let wander = [];
function initWander() {
  const field = $('crabField');
  field.innerHTML = '';
  wander = [];
  const vw = window.innerWidth, vh = window.innerHeight;
  const n = 6;
  for (let i = 0; i < n; i++) {
    const model = CRAB_MODELS[Math.floor(Math.random() * CRAB_MODELS.length)];
    const cell = [2, 3, 3, 4][Math.floor(Math.random() * 4)];
    const w = model[0].length * cell, h = model.length * cell;
    const el = document.createElement('div');
    el.className = 'wander';
    const sp = document.createElement('div');
    sp.className = 'wsprite';
    const nRows = model.length;
    sp.innerHTML = crabPartSVG(model, cell, 0, nRows - 2, nRows) +
      '<span class="legs l0">' + crabPartSVG(model, cell, nRows - 2, nRows, nRows) + '</span>' +
      '<span class="legs l1">' + crabPartSVG(crabAltLegs(model), cell, nRows - 2, nRows, nRows) + '</span>';
    el.appendChild(sp);
    field.appendChild(el);
    const a = Math.random() * Math.PI * 2;
    const spd = 16 + Math.random() * 26;
    wander.push({
      el, sp, w, h,
      x: Math.random() * Math.max(1, vw - w),
      y: Math.random() * Math.max(1, vh - h),
      vx: Math.cos(a) * spd, vy: Math.sin(a) * spd,
      turn: 1 + Math.random() * 2.5
    });
  }
}
function updateWander(dt) {
  const vw = window.innerWidth, vh = window.innerHeight;
  const speed = SPEEDS[speedIdx];
  // Wandering crabs stay above the mini-game strip (#gameZone) when it is on screen.
  let floor = vh;
  const zone = $('gameZone');
  if (zone) {
    const gr = zone.getBoundingClientRect();
    if (gr.height > 0 && gr.top < vh && gr.bottom > 0) floor = Math.max(0, Math.min(vh, gr.top));
  }
  for (const c of wander) {
    c.x += c.vx * dt * speed;
    c.y += c.vy * dt * speed;
    if (c.x < 0) { c.x = 0; c.vx = Math.abs(c.vx); }
    if (c.x > vw - c.w) { c.x = Math.max(0, vw - c.w); c.vx = -Math.abs(c.vx); }
    if (c.y < 0) { c.y = 0; c.vy = Math.abs(c.vy); }
    if (c.y > floor - c.h) { c.y = Math.max(0, floor - c.h); c.vy = -Math.abs(c.vy); }
    c.turn -= dt;
    if (c.turn <= 0) {
      const a = Math.random() * Math.PI * 2;
      const spd = 16 + Math.random() * 26;
      c.vx = Math.cos(a) * spd; c.vy = Math.sin(a) * spd;
      c.turn = 1 + Math.random() * 2.5;
    }
    c.el.style.transform = 'translate3d(' + c.x.toFixed(1) + 'px,' + c.y.toFixed(1) + 'px,0)';
    c.sp.style.transform = 'scaleX(' + (c.vx < 0 ? -1 : 1) + ')';
  }
}
/* ---------- caffeinate mini-crab (tracked x, no teleports) ---------- */
const MINI_BOX_W = 230, CRAB_W = 45, MINI_MAX_X = MINI_BOX_W - CRAB_W - 34;
let mini = { x: 92, y: 0, dir: 1, state: 'sleepy', jumpT: 0 };
let miniTimers = [], clawTimer = null, clawUp = false;
function clearMiniTimers() { miniTimers.forEach(clearTimeout); miniTimers = []; }
function stopClaw() {
  if (clawTimer) { clearInterval(clawTimer); clawTimer = null; }
  clawUp = false;
  $('miniCrab').innerHTML = crabSVG(CRAB_MODELS[0], 3);
}
function startClaw() {
  if (clawTimer) return;
  clawTimer = setInterval(() => {
    if (motionOff) return;
    clawUp = !clawUp;
    $('miniCrab').innerHTML = crabSVG(clawUp ? CRAB_MODELS[1] : CRAB_MODELS[0], 3);
  }, 380);
}
function setMini(state) {
  mini.state = state;
  const box = $('crabMini');
  box.classList.remove('sleepy', 'drinking', 'waking', 'running', 'idle');
  box.classList.add(state);
  if (state !== 'idle') stopClaw(); else startClaw();
  if (state === 'drinking') { mini.dir = 1; mini.y = 0; }
  if (state === 'waking') { mini.jumpT = 0; mini.y = 0; }
  if (state === 'running') { mini.dir = mini.x > MINI_MAX_X / 2 ? -1 : 1; }
  if (state === 'sleepy') { mini.y = 0; }
}
function coffeeSequence() {
  clearMiniTimers();
  setMini('drinking');
  miniTimers.push(setTimeout(() => setMini('waking'), 1500));
  miniTimers.push(setTimeout(() => setMini('running'), 2150));
  miniTimers.push(setTimeout(() => setMini('idle'), 4450));
}
function applyKeepAwake(on) {
  if (mini.state === 'sleepy' && !on) return;
  if (mini.state === 'idle' && on) return;
  if (mini.state === 'drinking' || mini.state === 'waking' || mini.state === 'running') return;
  setMini(on ? 'idle' : 'sleepy');
}
function updateMini(dt) {
  if (mini.state === 'running') {
    mini.x += mini.dir * 110 * SPEEDS[speedIdx] * dt;
    if (mini.x >= MINI_MAX_X) { mini.x = MINI_MAX_X; mini.dir = -1; }
    if (mini.x <= 0) { mini.x = 0; mini.dir = 1; }
  } else if (mini.state === 'waking') {
    mini.jumpT += dt;
    const ph = (mini.jumpT % 0.42) / 0.42;
    mini.y = ph < 0.5 ? -Math.sin(ph * Math.PI) * 14 : 0;
  } else if (mini.state === 'drinking') {
    mini.jumpT += dt;
    mini.y = Math.sin(mini.jumpT * 6) > 0.6 ? -1 : 0;
  } else {
    mini.y = 0;
  }
  $('miniCrab').style.transform = 'translate3d(' + mini.x.toFixed(1) + 'px,' + mini.y.toFixed(1) + 'px,0) scaleX(' + mini.dir + ')';
  $('miniCup').style.transform = 'translate3d(' + (mini.x + CRAB_W + 1).toFixed(1) + 'px,0,0)';
}
/* ---------- bottom-left controls ---------- */
const ICONS = {
  pause: [".###.###.",".###.###.",".###.###.",".###.###.",".###.###.",".###.###.",".###.###.",".###.###.",".###.###."],
  play: ["..#......","..##.....","..###....","..####...","..#####..","..####...","..###....","..##.....","..#......"],
  minus: [".........",".........",".........",".........",".#######.",".........",".........",".........","........."],
  plus: [".........","....#....","....#....","....#....",".#######.","....#....","....#....","....#....","........."],
  zoomOut: ["#########","#.......#","#.......#","#.......#","#.#####.#","#.......#","#.......#","#.......#","#########"],
  zoomIn: ["#########","#.......#","#...#...#","#...#...#","#.#####.#","#...#...#","#...#...#","#.......#","#########"],
  moon: ["...####..","..####...",".####....","####.....","####.....","####.....","####.....",".####....","..####..."],
  sun: ["....#....",".#.....#.","..#####..",".#.###.#.","#..###..#",".#.###.#.","..#####..",".#.....#.","....#...."]
};
const FONTS = [12, 13, 14, 15, 16, 17, 18, 20, 22];
const ZOOMS = [0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.4];
let fontIdx = 5, zoomIdx = 3;
function initControls() {
  $('btnMotion').innerHTML = pixSVG(ICONS.pause, 2.2);
  $('btnMinus').innerHTML = pixSVG(ICONS.minus, 2.3);
  $('btnPlus').innerHTML = pixSVG(ICONS.plus, 2.3);
  $('btnGuiMinus').innerHTML = pixSVG(ICONS.zoomOut, 2.3);
  $('btnGuiPlus').innerHTML = pixSVG(ICONS.zoomIn, 2.3);
  $('btnDark').innerHTML = pixSVG(ICONS.moon, 2.3);
  $('btnLight').innerHTML = pixSVG(ICONS.sun, 2.3);
  $('btnMotion').onclick = () => setMotion(!motionOff);
  $('btnMinus').onclick = () => changeSpeed(-1);
  $('btnPlus').onclick = () => changeSpeed(+1);
  $('btnGuiMinus').onclick = () => changeZoom(-1);
  $('btnGuiPlus').onclick = () => changeZoom(+1);
  $('btnFontMinus').onclick = () => changeFont(-1);
  $('btnFontPlus').onclick = () => changeFont(+1);
  $('btnDark').onclick = () => setTheme('dark');
  $('btnLight').onclick = () => setTheme('light');
  buildSwatches();
  try {
    if (localStorage.getItem('krabiki.theme') === 'light') setTheme('light'); else setTheme('dark');
    setPalette(localStorage.getItem('krabiki.palette') || 'rust');
    const si = parseInt(localStorage.getItem('krabiki.speed'), 10);
    if (si >= 0 && si < SPEEDS.length) speedIdx = si;
    document.documentElement.style.setProperty('--dscale', String(1 / SPEEDS[speedIdx]));
    const fi = parseInt(localStorage.getItem('krabiki.font'), 10);
    if (fi >= 0 && fi < FONTS.length) fontIdx = fi;
    const zi = parseInt(localStorage.getItem('krabiki.zoom'), 10);
    if (zi >= 0 && zi < ZOOMS.length) zoomIdx = zi;
    if (localStorage.getItem('krabiki.motion') === 'off') setMotion(true);
  } catch (e) {}
  applyFont(); applyZoom();
}
function setMotion(off) {
  motionOff = off;
  document.documentElement.classList.toggle('motion-off', off);
  const bm = $('btnMotion');
  bm.classList.toggle('active', off);
  bm.innerHTML = pixSVG(off ? ICONS.play : ICONS.pause, 2.2);
  bm.title = off ? 'плей (запустить движение)' : 'пауза (остановить движение)';
  try { localStorage.setItem('krabiki.motion', off ? 'off' : 'on'); } catch (e) {}
}
function changeSpeed(dir) {
  speedIdx = Math.max(0, Math.min(SPEEDS.length - 1, speedIdx + dir));
  document.documentElement.style.setProperty('--dscale', String(1 / SPEEDS[speedIdx]));
  try { localStorage.setItem('krabiki.speed', String(speedIdx)); } catch (e) {}
}
function applyFont() { document.documentElement.style.fontSize = FONTS[fontIdx] + 'px'; }
function changeFont(dir) {
  fontIdx = Math.max(0, Math.min(FONTS.length - 1, fontIdx + dir));
  applyFont();
  try { localStorage.setItem('krabiki.font', String(fontIdx)); } catch (e) {}
}
function applyZoom() {
  const z = String(ZOOMS[zoomIdx]);
  const h = document.querySelector('header.top'); if (h) h.style.zoom = z;
  const m = document.querySelector('main'); if (m) m.style.zoom = z;
}
function changeZoom(dir) {
  zoomIdx = Math.max(0, Math.min(ZOOMS.length - 1, zoomIdx + dir));
  applyZoom();
  try { localStorage.setItem('krabiki.zoom', String(zoomIdx)); } catch (e) {}
}
const PALETTES = {
  neon: { name: 'неон', dark: '#3fe0ff', light: '#007fa8' },
  amber: { name: 'янтарь', dark: '#ffb000', light: '#b26a00' },
  sepia: { name: 'сепия', dark: '#f0b35c', light: '#a8621a' },
  matrix: { name: 'матрица', dark: '#4dff88', light: '#147a3c' },
  magenta: { name: 'маджента', dark: '#ff5fd2', light: '#b81a88' },
  violet: { name: 'фиалка', dark: '#b78cff', light: '#5a2fc0' },
  rust: { name: 'ржавчина', dark: '#ff7a3c', light: '#c0521c' },
  graphite: { name: 'графит', dark: '#e8e8e8', light: '#333333' }
};
function buildSwatches() {
  const box = $('paletteSwatches');
  box.innerHTML = '';
  Object.keys(PALETTES).forEach(id => {
    const b = document.createElement('button');
    b.className = 'swatch';
    b.dataset.palette = id;
    b.title = PALETTES[id].name;
    b.onclick = () => setPalette(id);
    box.appendChild(b);
  });
}
function updateSwatchColors() {
  const light = document.documentElement.classList.contains('light');
  const cur = document.documentElement.getAttribute('data-theme') || 'rust';
  document.querySelectorAll('.swatch').forEach(b => {
    const p = PALETTES[b.dataset.palette];
    b.style.background = light ? p.light : p.dark;
    b.classList.toggle('active', cur === b.dataset.palette);
  });
}
function setPalette(name) {
  if (!PALETTES[name]) name = 'rust';
  document.documentElement.setAttribute('data-theme', name);
  updateSwatchColors();
  try { localStorage.setItem('krabiki.palette', name); } catch (e) {}
}
function setTheme(theme) {
  document.documentElement.classList.toggle('light', theme === 'light');
  $('btnDark').classList.toggle('active', theme !== 'light');
  $('btnLight').classList.toggle('active', theme === 'light');
  updateSwatchColors();
  try { localStorage.setItem('krabiki.theme', theme); } catch (e) {}
}
/* ---------- mode buttons ---------- */
let currentMode = 'replace';
function initModeButtons() {
  const btns = document.querySelectorAll('.modebtn');
  btns.forEach(b => {
    b.onclick = () => {
      btns.forEach(x => x.classList.remove('on'));
      b.classList.add('on');
      currentMode = b.dataset.mode || 'replace';
    };
  });
}
/* ---------- levels chips ---------- */
let currentLevels = '';
let levelsError = '';
const LEVEL_DASH_RE = /[\u2013\u2014\u2212]/g;
function validateLevels(v) {
  const s = (v || '').trim();
  if (!s) return '';
  const parts = s.replace(LEVEL_DASH_RE, '-').replace(/\s+/g, '').split(',');
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    if (!part) continue;
    if (part.indexOf('-') !== -1) {
      const bits = part.split('-');
      if (bits.length !== 2 || !/^\d+$/.test(bits[0]) || !/^\d+$/.test(bits[1])) return 'неверный диапазон: ' + part;
      const lo = parseInt(bits[0], 10), hi = parseInt(bits[1], 10);
      if (lo > hi || lo < 1 || hi > 60) return 'диапазон вне 1–60: ' + part;
    } else {
      if (!/^\d+$/.test(part)) return 'неверный уровень: ' + part;
      const n = parseInt(part, 10);
      if (n < 1 || n > 60) return 'уровень вне 1–60: ' + part;
    }
  }
  return '';
}
function normalizeLevels() {
  const v = $('levels').value.trim();
  levelsError = validateLevels(v);
  $('levels').classList.toggle('invalid', !!levelsError);
  const errEl = $('levelsErr');
  if (errEl) {
    errEl.textContent = levelsError;
    errEl.classList.toggle('hidden', !levelsError);
  }
  currentLevels = v;
  updateDryBtn();
  return v;
}
function updateDryBtn() {
  const btn = $('dryBtn');
  btn.disabled = !!levelsError;
  btn.textContent = levelsError
    ? 'исправь уровни (1–60)'
    : (currentLevels ? ('построить план (dry-run) для уровней ' + currentLevels)
      : 'построить план (dry-run) для всех уровней');
}
function clearLevelsError() {
  levelsError = '';
  $('levels').classList.remove('invalid');
  const errEl = $('levelsErr');
  if (errEl) { errEl.textContent = ''; errEl.classList.add('hidden'); }
}
function initLevelChips() {
  const chips = document.querySelectorAll('#levelChips button');
  chips.forEach(btn => {
    btn.onclick = () => {
      chips.forEach(b => b.classList.remove('on'));
      btn.classList.add('on');
      const lv = btn.dataset.lv;
      if (lv === '__custom__') {
        $('customLvRow').classList.remove('hidden');
        normalizeLevels();
        $('levels').focus();
      } else {
        $('customLvRow').classList.add('hidden');
        clearLevelsError();
        currentLevels = lv;
        updateDryBtn();
      }
    };
  });
  $('levels').oninput = normalizeLevels;
  $('levels').onchange = normalizeLevels;
}
/* ---------- state ---------- */
let state = null, plan = null;
function fmtEta(s) {
  if (s === null || s === undefined) return '—';
  if (s < 60) return s + ' с';
  const m = Math.floor(s / 60), sec = s % 60;
  return m + ' мин' + (sec ? ' ' + sec + ' с' : '');
}
function renderProgress(p) {
  const badge = $('stateBadge'), fill = $('barfill'), txt = $('bartext');
  if (!p.has_run) { badge.textContent = 'idle'; fill.style.width = '0%'; txt.textContent = '—'; return; }
  const c = p.counts || {};
  if (p.active) {
    badge.textContent = p.paused ? 'пауза' : 'выполняется';
    badge.className = p.paused ? 'err' : 'ok';
    fill.style.width = (p.percent || 0) + '%';
    txt.textContent = p.percent + '% | ' + p.done + ' / ' + p.total + ' | applied ' + (c.applied || 0)
      + ' | errors ' + (c.error || 0) + ' | conflicts ' + (c.conflict || 0)
      + (c.skipped ? ' | skipped ' + c.skipped : '')
      + ' | pending ' + (c.pending || 0)
      + ' | eta ' + fmtEta(p.eta_seconds) + ' | ' + p.rate_per_min + '/мин';
  } else {
    const st = p.status || 'idle';
    const bad = ['incomplete', 'interrupted', 'aborted', 'completed_with_errors', 'failed', 'running'];
    badge.textContent = st;
    badge.className = st === 'completed' ? 'ok' : (bad.indexOf(st) !== -1 ? 'err' : '');
    fill.style.width = (p.percent || 0) + '%';
    let line = (p.percent || 0) + '% | ' + p.done + ' / ' + p.total + ' | ' + (p.run_id || '');
    if (c.error || c.conflict || c.pending) {
      line += ' | errors ' + (c.error || 0) + ' | conflicts ' + (c.conflict || 0) + ' | pending ' + (c.pending || 0);
    }
    const extra = p.error_text || p.abort_reason || '';
    if (extra) line += ' | ' + extra;
    txt.textContent = line;
  }
  $('pauseBtn').disabled = !p.active || p.paused;
  $('contBtn').disabled = !p.active || !p.paused;
  $('verifyBtn').disabled = !p.has_run;
  $('rollbackBtn').disabled = !p.has_run;
}
async function refreshProgress() {
  try { renderProgress(await api('/api/progress')); } catch (e) {}
}
function renderState(s) {
  state = s;
  const isMac = String(s.platform || '').indexOf('darwin') === 0;
  $('caffRow').classList.toggle('hidden', !isMac);
  $('caffHelp').classList.toggle('hidden', !isMac);
  $('caffOther').classList.toggle('hidden', isMac);
  $('tokenState').textContent = s.token_file.exists ? ('токен сохранён: ' + s.token_file.path) : 'токен не задан';
  $('tokenState').className = s.token_file.exists ? 'ok' : 'err';
  $('keepAwake').checked = !!s.keep_awake;
  applyKeepAwake(!!s.keep_awake);
  plan = s.last_plan ? s.last_plan.summary : null;
  if (s.active) {
    $('applyBtn').disabled = true;
    $('applyBtn').textContent = 'выполняется…';
  } else {
    $('applyBtn').disabled = !(plan && plan.writes !== undefined);
    $('applyBtn').textContent = (plan && s.unfinished_run) ? 'продолжить прерванный импорт' : 'импортировать';
  }
  if (s.last_plan) { $('dryOut').textContent = 'план: ' + s.last_plan.path; }
  else if ($('dryOut').textContent.indexOf('план:') === 0) { $('dryOut').textContent = ''; }
  if (s.last_apply || s.last_verify) {
    showJson($('runOut'), { apply: s.last_apply, verify: s.last_verify });
  }
}
async function refreshState() { try { renderState(await api('/api/state')); } catch (e) {} }
/* ---------- diagnostics ---------- */
let diagData = null;
function renderDiag() {
  const box = $('diagOut');
  if (!diagData) { box.textContent = '—'; return; }
  const onlyErr = $('errOnly').checked;
  box.classList.remove('hidden');
  box.innerHTML = '';
  const lines = [];
  for (const c of (diagData.checks || [])) {
    const mark = c.pending ? '[ .. ]' : (c.ok ? '[ ok ]' : '[ !! ]');
    const cls = c.pending ? 'muted' : (c.ok ? 'okc' : 'errc');
    const html = '<span class="' + cls + '">' + mark + ' ' + esc(c.name) + ' — ' + esc(c.detail || '') + '</span>';
    lines.push({ html, err: !c.ok && !c.pending });
  }
  lines.push({ html: '', err: false });
  const raw = JSON.stringify(diagData, null, 2).split('\n');
  for (const ln of raw) {
    lines.push({ html: hlJson(ln), err: /error|mismatch|"ok": false|: false|\[ !! \]/i.test(ln) });
  }
  let shown = 0;
  for (const ln of lines) {
    if (onlyErr && !ln.err) continue;
    const d = document.createElement('div');
    d.className = 'line' + (ln.err ? 'errline' : '');
    d.innerHTML = ln.html || '&nbsp;';
    box.appendChild(d);
    shown++;
  }
  if (onlyErr && shown === 0) {
    const d = document.createElement('div'); d.className = 'line'; d.textContent = 'errors: none — всё в порядке';
    box.appendChild(d);
  }
}
/* ---------- actions ---------- */
$('saveToken').onclick = async () => {
  const t = $('token').value.trim();
  if (!t) { toast('вставь токен', 'err'); return; }
  try {
    const r = await api('/api/token', 'POST', { token: t });
    if (!r.ok) { toast(r.error || 'ошибка', 'err'); return; }
    $('token').value = '';
    await refreshState();
    toast('токен сохранён (файл 600)', 'ok');
  } catch (e) { toast('ошибка: ' + e.message, 'err'); }
};
$('checkBtn').onclick = async () => {
  $('checkOut').textContent = 'проверяю…';
  $('checkOut').className = 'muted';
  try {
    const r = await api('/api/check', 'POST', {});
    if (!r.ok) { $('checkOut').textContent = 'ошибка: ' + r.error; $('checkOut').className = 'err'; return; }
    const s = r.subscription || {};
    $('checkOut').textContent = 'подписка: ' + (s.type || '?') + ', active=' + s.active + ', max_level=' + s.max_level_granted;
    $('checkOut').className = 'ok';
    refreshDiag();
  } catch (e) { $('checkOut').textContent = 'ошибка: ' + e.message; $('checkOut').className = 'err'; }
};
$('dryBtn').onclick = async () => {
  if (levelsError) { toast(levelsError, 'err'); return; }
  $('dryOut').textContent = 'считаю план импорта…';
  $('dryOut').className = 'muted';
  $('planOut').classList.add('hidden');
  const dryTimer = setInterval(async () => {
    try {
      const s = await api('/api/dry-run-status');
      if (s && s.active && s.text) $('dryOut').textContent = s.text;
    } catch (e) {}
  }, 600);
  try {
    const r = await api('/api/dry-run', 'POST', {
      mode: currentMode, levels: currentLevels
    });
    if (!r.ok) { $('dryOut').textContent = 'ошибка: ' + r.error; $('dryOut').className = 'err'; return; }
    if (!state) state = {};
    state.last_plan = { path: r.plan, summary: r.summary };
    state.unfinished_run = null;
    state.active = false;
    renderState(state);
    $('dryOut').textContent = 'готово: ' + r.plan;
    $('dryOut').className = 'ok';
    showJson($('planOut'), { summary: r.summary, params: r.params, source: r.source });
  } catch (e) { $('dryOut').textContent = 'ошибка: ' + e.message; $('dryOut').className = 'err'; }
  finally { clearInterval(dryTimer); }
};
$('applyBtn').onclick = async () => {
  if (!state || !state.last_plan) { toast('сначала пробный прогон', 'err'); return; }
  const s = plan || {};
  const resumeNote = (state && state.unfinished_run)
    ? 'у этого плана есть незавершённый импорт (run ' + state.unfinished_run + ') — кнопка продолжит его (resume), не начиная заново.\n\n'
    : '';
  const ok = await uiConfirm('запустить импорт?',
    resumeNote +
    'записей: ' + (s.writes || '?') + ' (put ' + (s.put || 0) + ', post ' + (s.post || 0) + ')\n' +
    'skip: ' + (s.skip || 0) + '\neta: ' + (s.estimated_human_at_48rpm || '?') + '\n\n' +
    'во время импорта не редактируй синонимы/заметки в UI (ревью — можно).');
  if (!ok) return;
  try {
    const r = await api('/api/apply', 'POST', {});
    if (!r.ok) { toast(r.error || 'ошибка', 'err'); return; }
    $('runOut').classList.remove('hidden');
    $('applyBtn').disabled = true;
    $('applyBtn').textContent = 'выполняется…';
    if (state) { state.active = true; state.unfinished_run = r.run_id || state.unfinished_run || null; }
    if (r.resumed) {
      $('runOut').textContent = 'продолжаю прерванный импорт (run ' + (r.run_id || state.unfinished_run || '') +
        ', pid ' + r.pid + '), лог: ' + r.log;
      toast('продолжаю прерванный импорт', 'ok');
    } else {
      $('runOut').textContent = 'импорт запущен (pid ' + r.pid + '), лог: ' + r.log;
      toast('импорт запущен', 'ok');
    }
  } catch (e) { toast('ошибка: ' + e.message, 'err'); }
};
$('pauseBtn').onclick = async () => { try { await api('/api/pause', 'POST', {}); toast('пауза', 'ok'); await refreshProgress(); } catch (e) { toast(e.message, 'err'); } };
$('contBtn').onclick = async () => { try { await api('/api/continue', 'POST', {}); toast('продолжаем', 'ok'); await refreshProgress(); } catch (e) { toast(e.message, 'err'); } };
$('keepAwake').onchange = async () => {
  const on = $('keepAwake').checked;
  if (on) { coffeeSequence(); } else { clearMiniTimers(); setMini('sleepy'); }
  try { await api('/api/keep-awake', 'POST', { enabled: on }); } catch (e) {}
};
$('verifyBtn').onclick = async () => {
  $('runOut').classList.remove('hidden');
  $('runOut').textContent = 'verify… (одна коллекция GET, ~10–20 с)';
  try {
    const r = await api('/api/verify', 'POST', {});
    showJson($('runOut'), r);
    toast(r.ok ? 'verify ok' : 'verify: ошибка', r.ok ? 'ok' : 'err');
  } catch (e) { $('runOut').textContent = 'ошибка: ' + e.message; toast(e.message, 'err'); }
};
$('rollbackBtn').onclick = async () => {
  const c = await uiPrompt('откат последнего запуска', 'это вернёт синонимы к состоянию до импорта (заметки не тронет).\nдля подтверждения введи ROLLBACK:', 'ROLLBACK');
  if (c === null) return;
  if (c.trim() !== 'ROLLBACK') { toast('откат отменён (нужно ввести ROLLBACK)', 'err'); return; }
  try {
    const r = await api('/api/rollback', 'POST', { confirm: 'ROLLBACK' });
    $('runOut').classList.remove('hidden');
    $('runOut').textContent = r.ok ? ('откат запущен (pid ' + r.pid + '), лог: ' + r.log) : ('ошибка: ' + (r.error || ''));
    toast(r.ok ? 'откат запущен' : (r.error || 'ошибка'), r.ok ? 'ok' : 'err');
  } catch (e) { toast('ошибка: ' + e.message, 'err'); }
};
async function refreshDiag() {
  try { diagData = await api('/api/diagnostics'); renderDiag(); }
  catch (e) { $('diagOut').textContent = 'ошибка: ' + e.message; }
}
$('errOnly').onchange = () => { if (diagData) renderDiag(); };

/* ---------- main loop ---------- */
let lastT = 0;
function loop(now) {
  const dt = Math.min(0.05, (now - lastT) / 1000 || 0);
  lastT = now;
  if (!motionOff && !document.hidden) { updateWander(dt); updateMini(dt); if (gameCtx) updateGame(dt); }
  requestAnimationFrame(loop);
}
/* ---------- dependencies (section 00) ---------- */
let depsData = null;
async function refreshDeps() {
  try {
    depsData = await api('/api/deps');
    const st = $('depStatus');
    if (depsData.ok) { st.textContent = '● все зависимости на месте'; st.className = 'depstat ok'; }
    else { st.textContent = '● проблемы: ' + (depsData.problems || []).join(', '); st.className = 'depstat err'; }
    const box = $('depList'); box.innerHTML = '';
    for (const c of (depsData.checks || [])) {
      const d = document.createElement('div'); d.className = 'dep';
      d.innerHTML = '<span class="' + (c.ok ? 'okc' : 'errc') + '">' + (c.ok ? '[ ok ]' : '[ !! ]') +
        '</span><span>' + esc(c.name) + ' — ' + esc(c.detail || '') + '</span>';
      box.appendChild(d);
    }
    $('depsInstall').disabled = !(depsData.missing || []).length;
  } catch (e) {
    $('depStatus').textContent = 'ошибка: ' + e.message; $('depStatus').className = 'depstat err';
  }
}
$('depsBtn').onclick = refreshDeps;
$('depsInstall').onclick = async () => {
  $('depsInstall').disabled = true;
  $('depStatus').textContent = 'устанавливаю…'; $('depStatus').className = 'depstat';
  try {
    const r = await api('/api/deps/install', 'POST', {});
    if (r.ok) toast('установлено: ' + ((r.installed || []).join(', ') || 'ничего'), 'ok');
    else toast('не удалось установить: ' + (r.error || r.log || 'см. лог'), 'err');
  } catch (e) { toast('ошибка: ' + e.message, 'err'); }
  await refreshDeps();
};

/* ---------- self-uninstall (section 06) ---------- */
let uninstallData = null;
let uninstallStep = 0;
function fmtSize(n) {
  if (!n) return '0 б';
  const kb = n / 1024;
  if (kb < 1024) return Math.round(kb) + ' КБ';
  return (kb / 1024).toFixed(1) + ' МБ';
}
async function refreshUninstall() {
  try { uninstallData = await api('/api/uninstall'); renderUninstall(); } catch (e) {}
}
function renderUninstall() {
  const box = $('uninstallList'); box.innerHTML = '';
  for (const it of (uninstallData.items || [])) {
    if (!it.exists) continue;
    const lab = document.createElement('label');
    lab.className = 'chk' + (it.disabled ? ' disabled' : '');
    const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.dataset.uid = it.id;
    cb.checked = !!it.default && !it.disabled;
    cb.disabled = !!it.disabled;
    const sp = document.createElement('span');
    sp.appendChild(document.createTextNode(it.label + ' '));
    const sz = document.createElement('span');
    sz.className = 'sz'; sz.textContent = fmtSize(it.size);
    sp.appendChild(sz);
    if (it.note) sp.appendChild(document.createTextNode(' — ' + it.note));
    lab.appendChild(cb); lab.appendChild(sp); box.appendChild(lab);
  }
}
function setUninstallStep(step) {
  uninstallStep = step;
  [['uninstallBtn2', 1], ['uninstallBtn3', 2]].forEach(([id, need]) => {
    const b = $(id);
    if (step >= need && b.classList.contains('hidden')) {
      b.classList.remove('hidden'); b.classList.remove('appear');
      void b.offsetWidth; b.classList.add('appear');
    } else if (step < need && !b.classList.contains('hidden')) {
      b.classList.add('hidden'); b.classList.remove('appear');
    }
  });
}
$('uninstallRefresh').onclick = () => { setUninstallStep(0); refreshUninstall(); };
$('uninstallBtn').onclick = () => { setUninstallStep(1); };
$('uninstallBtn2').onclick = () => { setUninstallStep(2); };
$('uninstallBtn3').onclick = async () => {
  const ids = Array.from(document.querySelectorAll('#uninstallList input:checked')).map(x => x.dataset.uid);
  if (!ids.length) { toast('нечего удалять', 'err'); return; }
  try {
    const r = await api('/api/uninstall', 'POST', { confirm: 'UNINSTALL', items: ids });
    if (r.ok) toast('удалено: ' + (r.removed || []).length + ' поз.', 'ok');
    else toast('ошибки: ' + (r.errors || []).join('; '), 'err');
    if (r.stopped) {
      document.body.innerHTML = '<div style="padding:48px;text-align:center;font-size:1.1rem">krabiki уничтожен. спасибо, что пользовались!<br>не забудьте отозвать personal api token в настройках wanikani (settings → api tokens → revoke).<br>можно закрыть вкладку.</div>';
      return;
    }
    setUninstallStep(0);
    await refreshUninstall();
  } catch (e) { toast('ошибка: ' + e.message, 'err'); }
};

/* ---------- мини-игра: крабик-бегунок (внизу страницы, после main) ---------- */
const GAME_ROCKS = [
  ["..##..", ".####.", "######"],
  ["..##..", "..##..", ".####.", ".####.", "######", "######"],
  ["..###....", ".#####...", "#######..", "#########"],
  [".##...##...", "####.####..", "###########"],
  ["..####..", ".######.", ".######.", "########", "########", "########", "########"],
  ["#.#.#", "#.#.#", "#####", ".###.", "..#..", "..#.."],
  ["..###..", ".#####.", "#######", ".#.#.#."]
];
const GAME_GROUND = 24, GAME_CRAB_X = 28, GAME_CRAB_CELL = 3, GAME_ROCK_CELL = 4;
const GAME_GRAVITY = 1700, GAME_JUMP_V = 550, GAME_JUMP_CUT = 0.42, GAME_H = 160;
let gameCanvas = null, gameCtx = null, gameW = 600, gameH = GAME_H;
let gameState = 'ready', gameScore = 0, gameBest = 0, gameSpeed = 170, gameAnim = 0;
let gameY = 0, gameVy = 0, gameObs = [], gameSpawnIn = 0.9, gameHeld = false;

function gameCss(name) {
  try { return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#8a8a8a'; }
  catch (e) { return '#8a8a8a'; }
}
function gameGroundY() { return gameH - GAME_GROUND; }
function gameCrabArt(t) {
  const rows = LOGO_ART.slice();
  if ((t % 0.24) < 0.12) {
    for (let i = rows.length - 2; i < rows.length; i++) rows[i] = rows[i].slice(1) + rows[i][0];
  }
  return rows;
}
function gameDrawPixels(ctx, art, x, y, cell, body, eye) {
  for (let r = 0; r < art.length; r++) {
    const row = art[r];
    for (let c = 0; c < row.length; c++) {
      const ch = row[c];
      if (ch === '.' || ch === ' ') continue;
      ctx.fillStyle = ch === 'o' ? (eye || body) : body;
      ctx.fillRect(x + c * cell, y + r * cell, cell, cell);
    }
  }
}
function gameCrabBox() {
  const cw = 19 * GAME_CRAB_CELL, ch = 10 * GAME_CRAB_CELL;
  const top = gameGroundY() - ch - gameY;
  return { x: GAME_CRAB_X + 6, y: top + 5, w: cw - 12, h: ch - 5 };
}
function gameUpdateHud() {
  const s = $('gameScore'), b = $('gameBest');
  if (s) s.textContent = 'счёт ' + gameScore;
  if (b) b.textContent = 'рекорд ' + Math.max(gameBest, gameScore);
}
function gameReset() {
  gameState = 'ready'; gameScore = 0; gameSpeed = 170; gameAnim = 0;
  gameY = 0; gameVy = 0; gameObs = []; gameSpawnIn = 0.9; gameHeld = false;
  gameUpdateHud();
}
function gameStart() {
  gameState = 'running'; gameScore = 0; gameSpeed = 170; gameAnim = 0;
  gameY = 0; gameVy = 0; gameObs = []; gameSpawnIn = 0.9; gameHeld = false;
  gameUpdateHud();
}
/* press on a fresh keydown / pointerdown: starts the run or jumps (held -> higher) */
function gameJumpPress() {
  if (gameState === 'over') { gameStart(); return; }
  if (gameState === 'ready') { gameStart(); return; }
  if (gameState === 'running' && gameY <= 0.01 && gameVy <= 0) { gameVy = GAME_JUMP_V; gameHeld = true; }
}
/* release while rising cuts the jump: tap = short hop, hold = full jump.
   A key that is still held at landing never re-jumps by itself (keydown repeat
   events are ignored); a new press is required. */
function gameJumpRelease() {
  if (gameState === 'running' && gameHeld && gameVy > 0) gameVy *= GAME_JUMP_CUT;
  gameHeld = false;
}
function gameOver() {
  gameState = 'over';
  if (gameScore > gameBest) gameBest = gameScore;
  gameUpdateHud();
}
function gameSpawn() {
  const art = GAME_ROCKS[Math.floor(Math.random() * GAME_ROCKS.length)];
  gameObs.push({ art: art, x: gameW + 12, w: art[0].length * GAME_ROCK_CELL, h: art.length * GAME_ROCK_CELL });
  const gapTime = Math.max(0.76, 1.28 - gameScore * 0.012) + Math.random() * 0.6;
  gameSpawnIn = gapTime;
}
function updateGame(dt) {
  if (!gameCtx) return;
  gameAnim += dt;
  if (gameState === 'running') {
    gameVy -= GAME_GRAVITY * dt;
    gameY += gameVy * dt;
    if (gameY <= 0) { gameY = 0; gameVy = 0; }
    gameSpeed = 170 + Math.min(190, gameScore * 5);
    gameSpawnIn -= dt;
    if (gameSpawnIn <= 0) gameSpawn();
    for (const ob of gameObs) {
      ob.x -= gameSpeed * dt;
      if (!ob.counted && ob.x + ob.w < GAME_CRAB_X) { ob.counted = true; gameScore += 1; gameUpdateHud(); }
    }
    gameObs = gameObs.filter((ob) => ob.x + ob.w > -24);
    const gy = gameGroundY(), cb = gameCrabBox();
    for (const ob of gameObs) {
      const ox = ob.x + 2, oy = gy - ob.h + 2, ow = ob.w - 4, oh = ob.h - 2;
      if (cb.x < ox + ow && cb.x + cb.w > ox && cb.y < oy + oh && cb.y + cb.h > oy) { gameOver(); break; }
    }
  }
  gameDraw();
}
function gameDraw() {
  if (!gameCtx) return;
  const ctx = gameCtx, W = gameW, H = gameH, gy = gameGroundY();
  const cyan = gameCss('--cyan');
  ctx.clearRect(0, 0, W, H);
  // ground: slow crawling dashed line with soft glow
  ctx.save();
  ctx.strokeStyle = gameCss('--muted');
  ctx.shadowColor = cyan;
  ctx.shadowBlur = 6;
  ctx.globalAlpha = 0.6;
  ctx.lineWidth = 2;
  ctx.setLineDash([7, 9]);
  ctx.lineDashOffset = -((gameAnim * (gameState === 'running' ? gameSpeed * 0.22 : 12)) % 16);
  ctx.beginPath(); ctx.moveTo(10, gy + 1); ctx.lineTo(W - 10, gy + 1); ctx.stroke();
  ctx.restore();
  // obstacles with glow
  ctx.save();
  ctx.shadowColor = cyan;
  ctx.shadowBlur = 10;
  for (const ob of gameObs) gameDrawPixels(ctx, ob.art, Math.round(ob.x), gy - ob.h, GAME_ROCK_CELL, cyan);
  ctx.restore();
  // crab with warm glow
  const cw = 19 * GAME_CRAB_CELL, ch = 10 * GAME_CRAB_CELL;
  const art = gameCrabArt(gameState === 'running' && gameY <= 0 ? gameAnim : 0);
  ctx.save();
  ctx.shadowColor = 'rgba(255,90,60,.85)';
  ctx.shadowBlur = 12;
  gameDrawPixels(ctx, art, GAME_CRAB_X, Math.round(gy - ch - gameY), GAME_CRAB_CELL, '#ff5a3c', '#160609');
  ctx.restore();
  if (gameState !== 'running') {
    ctx.save();
    ctx.textAlign = 'center';
    ctx.font = "600 14px 'Epilepsy Sans', sans-serif";
    ctx.fillStyle = gameCss('--fg');
    ctx.shadowColor = gameCss('--cyan');
    ctx.shadowBlur = 8;
    const msg = gameState === 'ready'
      ? 'пробел или клик'
      : 'игра окончена, счёт ' + gameScore + '. пробел или клик — заново';
    ctx.fillText(msg, W / 2, H * 0.42);
    ctx.restore();
  }
}
function gameFit() {
  if (!gameCanvas) return;
  const dpr = window.devicePixelRatio || 1;
  const cssW = Math.max(240, gameCanvas.clientWidth || 600);
  gameW = cssW; gameH = GAME_H;
  gameCanvas.width = Math.round(cssW * dpr);
  gameCanvas.height = Math.round(GAME_H * dpr);
  gameCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  gameDraw();
}
function initGame() {
  gameCanvas = $('gameCanvas');
  if (!gameCanvas || !gameCanvas.getContext) return;
  gameCtx = gameCanvas.getContext('2d');
  gameFit();
  window.addEventListener('resize', gameFit);
  gameCanvas.addEventListener('keydown', (e) => {
    if (e.code === 'Space' || e.key === ' ' || e.key === 'ArrowUp' || e.key === 'Enter') {
      e.preventDefault();
      if (e.repeat) return;
      gameJumpPress();
    }
  });
  gameCanvas.addEventListener('keyup', (e) => {
    if (e.code === 'Space' || e.key === ' ' || e.key === 'ArrowUp' || e.key === 'Enter') {
      e.preventDefault();
      gameJumpRelease();
    }
  });
  gameCanvas.addEventListener('pointerdown', (e) => {
    e.preventDefault(); gameCanvas.focus(); gameJumpPress();
  });
  window.addEventListener('pointerup', () => gameJumpRelease());
  gameCanvas.addEventListener('pointercancel', () => gameJumpRelease());
  gameCanvas.addEventListener('blur', () => gameJumpRelease());
  gameReset();
}

/* ---------- init ---------- */
$('logoMark').innerHTML = crabSVG(LOGO_ART, 2.6);
$('icoCrab').innerHTML = crabSVG(LOGO_ART, 1.15);
$('icoTg').innerHTML = pixSVG([
  "...........",
  ".........#.",
  "........###",
  ".......####",
  "......#####",
  ".....#####.",
  "....####...",
  "...###.....",
  "..#........"
], 1.8);
initControls();
initWander();
initModeButtons();
initLevelChips();
initTicker();
$('miniCrab').innerHTML = crabSVG(CRAB_MODELS[0], 3);
$('miniCup').innerHTML = artToSVG(CUP_ART, 3);
updateMini(0);
refreshState();
refreshDiag();
refreshDeps();
refreshUninstall();
requestAnimationFrame(loop);
initGame();
refreshProgress();
/* background tabs do not poll: timers only tick while the page is visible */
setInterval(() => { if (!document.hidden) refreshDiag(); }, 2500);
setInterval(() => { if (!document.hidden) refreshDeps(); }, 30000);
setInterval(() => { if (!document.hidden) refreshProgress(); }, 1000);
setInterval(() => { if (!document.hidden) refreshState(); }, 5000);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) { refreshState(); refreshProgress(); refreshDiag(); refreshDeps(); refreshUninstall(); }
});
</script>
</body>
</html>
"""
