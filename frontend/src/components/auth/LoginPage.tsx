import { FormEvent, useEffect, useRef, useState } from "react";
import {
  Activity,
  ArrowRight,
  ClipboardCheck,
  Eye,
  EyeOff,
  Lock,
  ShieldCheck,
  Sparkles,
  User,
} from "lucide-react";
import { api, getErrorMessage } from "../../api/client";
import { Role } from "../../types/medisight";

interface LoginResult {
  token: string;
  actor_id: string;
  role: Role;
  username: string;
}

interface Props {
  onSuccess: (res: LoginResult) => void;
}

const DEMO_ROLES: Array<{ role: Role; label: string; user: string; desc: string; badge: string }> = [
  {
    role: "REGIONAL_ADMIN",
    label: "Regional Admin",
    user: "admin_regional",
    desc: "Approve transfers, run MILP, simulate crises",
    badge: "bg-blue-500/20 text-blue-300 border-blue-400/30",
  },
  {
    role: "LOGISTICS_OPERATOR",
    label: "Logistics Operator",
    user: "logistics_op",
    desc: "Dispatch shipments & confirm receipts",
    badge: "bg-emerald-500/20 text-emerald-300 border-emerald-400/30",
  },
  {
    role: "PHARMACY_OFFICER",
    label: "Pharmacy Officer",
    user: "pharmacist_a",
    desc: "Facility dispensing & local stock verification",
    badge: "bg-amber-500/20 text-amber-300 border-amber-400/30",
  },
  {
    role: "AUDITOR",
    label: "Compliance Auditor",
    user: "auditor_1",
    desc: "Read-only inspection of ledger & audit logs",
    badge: "bg-purple-500/20 text-purple-300 border-purple-400/30",
  },
];

interface Node3D {
  x: number;
  y: number;
  z: number;
  r: number;
  hue: string;
}

function Network3DCanvas() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const mouseRef = useRef({ x: 0, y: 0 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let animId = 0;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = window.innerWidth * dpr;
      canvas.height = window.innerHeight * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);

    const onMove = (e: MouseEvent) => {
      mouseRef.current.x = (e.clientX / window.innerWidth - 0.5) * 0.8;
      mouseRef.current.y = (e.clientY / window.innerHeight - 0.5) * 0.8;
    };
    window.addEventListener("mousemove", onMove);

    // Build Fibonacci 3D sphere of healthcare supply nodes + outer orbital ring
    const nodes: Node3D[] = [];
    const count = 44;
    const goldenAngle = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < count; i++) {
      const y = 1 - (i / (count - 1)) * 2;
      const radiusAtY = Math.sqrt(1 - y * y);
      const theta = goldenAngle * i;
      const scale = 215;
      nodes.push({
        x: Math.cos(theta) * radiusAtY * scale,
        y: y * scale,
        z: Math.sin(theta) * radiusAtY * scale,
        r: i % 5 === 0 ? 5.2 : 3.0,
        hue: i % 4 === 0 ? "#34d399" : i % 3 === 0 ? "#38bdf8" : "#60a5fa",
      });
    }
    for (let i = 0; i < 16; i++) {
      const a = (i / 16) * Math.PI * 2;
      nodes.push({
        x: Math.cos(a) * 310,
        y: Math.sin(a * 2) * 45,
        z: Math.sin(a) * 310,
        r: 2.4,
        hue: "#a78bfa",
      });
    }

    // Precompute neighbor edges for 3D supply mesh
    const edges: Array<[number, number]> = [];
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const dx = nodes[i].x - nodes[j].x;
        const dy = nodes[i].y - nodes[j].y;
        const dz = nodes[i].z - nodes[j].z;
        if (dx * dx + dy * dy + dz * dz < 145 * 145) {
          edges.push([i, j]);
        }
      }
    }

    let angleY = 0.4;
    let angleX = 0.25;

    const render = () => {
      const w = window.innerWidth;
      const h = window.innerHeight;
      ctx.clearRect(0, 0, w, h);

      if (!reducedMotion) {
        angleY += 0.0035;
        angleX += (mouseRef.current.y * 0.45 - angleX) * 0.03;
      }

      const cosY = Math.cos(angleY + mouseRef.current.x * 0.5);
      const sinY = Math.sin(angleY + mouseRef.current.x * 0.5);
      const cosX = Math.cos(angleX);
      const sinX = Math.sin(angleX);

      const cx = w < 1024 ? w * 0.5 : w * 0.29;
      const cy = h * 0.5;
      const fov = 560;

      const projected = nodes.map((n, idx) => {
        // Rotate around Y then X
        const x1 = n.x * cosY - n.z * sinY;
        const z1 = n.z * cosY + n.x * sinY;
        const y2 = n.y * cosX - z1 * sinX;
        const z2 = z1 * cosX + n.y * sinX;

        const depth = fov / (fov + z2 + 280);
        return {
          idx,
          sx: cx + x1 * depth,
          sy: cy + y2 * depth,
          z: z2,
          scale: depth,
          r: n.r * depth,
          hue: n.hue,
        };
      });

      // Draw 3D edges
      for (const [i, j] of edges) {
        const a = projected[i];
        const b = projected[j];
        const avgZ = (a.z + b.z) * 0.5;
        const alpha = Math.max(0.04, Math.min(0.32, (280 - avgZ) / 900));
        ctx.strokeStyle = `rgba(96, 165, 250, ${alpha})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        ctx.stroke();
      }

      // Depth sort nodes far-to-near
      projected.sort((a, b) => b.z - a.z);
      for (const p of projected) {
        const alpha = Math.max(0.25, Math.min(1, (320 - p.z) / 520));
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.fillStyle = p.hue;
        ctx.shadowColor = p.hue;
        ctx.shadowBlur = p.r * 3.2;
        ctx.beginPath();
        ctx.arc(p.sx, p.sy, Math.max(1.2, p.r), 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }

      if (!reducedMotion) {
        animId = requestAnimationFrame(render);
      }
    };

    render();

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", resize);
      window.removeEventListener("mousemove", onMove);
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      className="fixed inset-0 h-full w-full pointer-events-none"
    />
  );
}

export function LoginPage({ onSuccess }: Props) {
  const [username, setUsername] = useState("admin_regional");
  const [password, setPassword] = useState("admin123");
  const [showPwd, setShowPwd] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tilt, setTilt] = useState({ rx: 0, ry: 0 });

  const handleCardMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = (e.clientX - rect.left) / rect.width - 0.5;
    const py = (e.clientY - rect.top) / rect.height - 0.5;
    setTilt({ rx: -py * 5, ry: px * 5 });
  };

  const resetTilt = () => setTilt({ rx: 0, ry: 0 });

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await api.login(username.trim(), password);
      onSuccess({
        token: res.token,
        actor_id: res.actor_id,
        role: res.role as Role,
        username: res.username,
      });
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Authentication failed"));
    } finally {
      setLoading(false);
    }
  };

  const handleDemoRole = async (role: Role) => {
    setError(null);
    setLoading(true);
    try {
      const res = await api.demoSwitch(role);
      onSuccess({
        token: res.token,
        actor_id: res.actor_id,
        role: res.role as Role,
        username: res.username,
      });
    } catch (err: unknown) {
      setError(getErrorMessage(err, "Demo sign-in failed"));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative min-h-screen overflow-x-hidden overflow-y-auto bg-slate-950 text-slate-100 flex items-center justify-center p-4 sm:p-8">
      {/* Ambient radial gradients */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 bg-[radial-gradient(circle_at_25%_35%,rgba(37,99,235,0.22),transparent_55%),radial-gradient(circle_at_80%_70%,rgba(16,185,129,0.16),transparent_50%)]"
      />

      {/* Interactive 3D Supply Network Sphere */}
      <Network3DCanvas />

      <div className="relative z-10 w-full max-w-5xl grid grid-cols-1 lg:grid-cols-12 gap-8 items-center">
        {/* Left Hero Column */}
        <div className="lg:col-span-6 space-y-6 text-left">
          <div className="inline-flex items-center gap-2 rounded-full border border-blue-400/30 bg-blue-500/10 px-3.5 py-1.5 text-xs font-medium text-blue-300 backdrop-blur-md">
            <Sparkles className="w-3.5 h-3.5" aria-hidden="true" />
            <span>PromptWars × TCU · Healthcare Supply Intelligence</span>
          </div>

          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="p-2.5 rounded-xl bg-gradient-to-br from-blue-500 to-emerald-500 shadow-lg shadow-blue-500/25 animate-float-slow">
                <ClipboardCheck className="w-7 h-7 text-white" aria-hidden="true" />
              </div>
              <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-white">
                MEDISIGHT <span className="text-transparent bg-clip-text bg-gradient-to-r from-blue-400 to-emerald-400">AI</span>
              </h1>
            </div>
            <p className="text-base sm:text-lg text-slate-300 leading-relaxed max-w-lg">
              See shortages before they happen. Move medicines before they&apos;re wasted.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 backdrop-blur-md p-3.5">
              <div className="text-xs text-slate-400">Forecasting</div>
              <div className="mt-1 text-sm font-semibold text-white flex items-center gap-1.5">
                <Activity className="w-4 h-4 text-blue-400" aria-hidden="true" />
                SBA + RidgeCV
              </div>
            </div>
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 backdrop-blur-md p-3.5">
              <div className="text-xs text-slate-400">Optimization</div>
              <div className="mt-1 text-sm font-semibold text-white">3-Stage MILP</div>
            </div>
            <div className="rounded-xl border border-slate-800/80 bg-slate-900/60 backdrop-blur-md p-3.5">
              <div className="text-xs text-slate-400">Ledger Integrity</div>
              <div className="mt-1 text-sm font-semibold text-white flex items-center gap-1.5">
                <ShieldCheck className="w-4 h-4 text-emerald-400" aria-hidden="true" />
                RBAC + SHA-256
              </div>
            </div>
          </div>
        </div>

        {/* Right 3D Floating Glassmorphic Login Card */}
        <div
          className="lg:col-span-6"
          style={{ perspective: "1200px" }}
          onMouseMove={handleCardMove}
          onMouseLeave={resetTilt}
        >
          <div
            className="rounded-2xl border border-white/15 bg-slate-900/75 backdrop-blur-xl p-6 sm:p-8 shadow-2xl shadow-blue-950/60 transition-transform duration-200 ease-out"
            style={{
              transform: `rotateX(${tilt.rx}deg) rotateY(${tilt.ry}deg)`,
              transformStyle: "preserve-3d",
            }}
          >
            <div className="mb-6">
              <h2 className="text-xl font-semibold text-white">Sign in to Operations Console</h2>
              <p className="text-xs text-slate-400 mt-1">
                Authenticated Bearer session with role-based access control
              </p>
            </div>

            {error && (
              <div
                role="alert"
                aria-live="polite"
                className="mb-4 rounded-lg border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200"
              >
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label htmlFor="login-username" className="block text-xs font-medium text-slate-300 mb-1.5">
                  Username
                </label>
                <div className="relative">
                  <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
                  <input
                    id="login-username"
                    type="text"
                    autoComplete="username"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950/70 pl-9 pr-3 py-2.5 text-sm text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                    placeholder="admin_regional"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="login-password" className="block text-xs font-medium text-slate-300 mb-1.5">
                  Password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" aria-hidden="true" />
                  <input
                    id="login-password"
                    type={showPwd ? "text" : "password"}
                    autoComplete="current-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950/70 pl-9 pr-10 py-2.5 text-sm text-white placeholder-slate-500 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/40"
                    placeholder="••••••••"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPwd(!showPwd)}
                    aria-label={showPwd ? "Hide password" : "Show password"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 rounded"
                  >
                    {showPwd ? <EyeOff className="w-4 h-4" aria-hidden="true" /> : <Eye className="w-4 h-4" aria-hidden="true" />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                disabled={loading}
                className="w-full flex items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-blue-600 to-emerald-600 hover:from-blue-500 hover:to-emerald-500 px-4 py-2.5 text-sm font-semibold text-white shadow-lg shadow-blue-600/25 transition disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-400"
              >
                <span>{loading ? "Signing in..." : "Sign In"}</span>
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </button>
            </form>

            <div className="mt-6 pt-5 border-t border-slate-800">
              <div className="flex items-center justify-between mb-3">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Quick Role Access (Demo)
                </span>
                <span className="text-[11px] text-slate-500">1-Click RBAC Session</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {DEMO_ROLES.map((item) => (
                  <button
                    key={item.role}
                    type="button"
                    disabled={loading}
                    onClick={() => handleDemoRole(item.role)}
                    className="text-left rounded-lg border border-slate-800 bg-slate-950/60 hover:bg-slate-800/80 hover:border-slate-700 p-2.5 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:opacity-50"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-semibold text-white">{item.label}</span>
                      <span className={`text-[10px] px-1.5 py-0.5 rounded border ${item.badge}`}>
                        {item.user}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-400 mt-1 line-clamp-1">{item.desc}</p>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
