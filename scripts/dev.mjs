import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import process from "node:process";

const ROOT = path.resolve(import.meta.dirname, "..");
const isWin = process.platform === "win32";
const withTauri = process.argv.includes("--tauri");

function buildAugmentedEnv() {
  const env = { ...process.env };
  if (isWin) {
    const extraDirs = [
      "C:\\Program Files\\nodejs",
      path.join(os.homedir(), ".cargo", "bin"),
    ].filter((dir) => fs.existsSync(dir));

    const currentPath = env.PATH || env.Path || "";
    const missing = extraDirs.filter(
      (dir) => !currentPath.toLowerCase().includes(dir.toLowerCase())
    );
    if (missing.length > 0) {
      env.PATH = `${missing.join(";")};${currentPath}`;
      env.Path = env.PATH;
    }
  }
  return env;
}

function resolvePython() {
  const venvCandidates = isWin
    ? [
        path.join(ROOT, ".venv", "Scripts", "python.exe"),
        path.join(ROOT, "backend", ".venv", "Scripts", "python.exe"),
      ]
    : [
        path.join(ROOT, ".venv", "bin", "python"),
        path.join(ROOT, "backend", ".venv", "bin", "python"),
      ];

  for (const candidate of venvCandidates) {
    if (fs.existsSync(candidate)) return candidate;
  }
  return isWin ? "python" : "python3";
}

function killProcessTree(pid) {
  if (!pid) return;
  try {
    if (isWin) {
      spawnSync("taskkill", ["/PID", String(pid), "/T", "/F"], {
        stdio: "ignore",
        windowsHide: true,
      });
    } else {
      process.kill(-pid, "SIGTERM");
    }
  } catch {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // Proceso ya finalizado
    }
  }
}

const env = buildAugmentedEnv();
const pythonBin = resolvePython();
const children = [];
let shuttingDown = false;

function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;

  console.log("\n[sitges-home] Cerrando procesos hijos...");
  for (const entry of children) {
    if (entry.child.pid && entry.child.exitCode === null) {
      killProcessTree(entry.child.pid);
    }
  }

  // Liberar stdin para devolver el prompt de PowerShell inmediatamente
  if (process.stdin && typeof process.stdin.pause === "function") {
    process.stdin.pause();
  }
  process.exit(exitCode);
}

function startProcess(label, command, args, { primary = false } = {}) {
  console.log(`[sitges-home] Iniciando ${label}: ${command} ${args.join(" ")}`);
  const child = spawn(command, args, {
    cwd: ROOT,
    env,
    stdio: "inherit",
    shell: isWin && command.endsWith(".cmd"),
    detached: !isWin,
  });

  children.push({ label, child });

  child.on("close", (code) => {
    if (shuttingDown) return;
    if (primary) {
      console.log(`[sitges-home] ${label} finalizó (código ${code ?? 0}). Deteniendo backend...`);
      shutdown(code ?? 0);
    } else if (code !== null && code !== 0) {
      console.error(`[sitges-home] ${label} finalizó inesperadamente con código ${code}`);
    }
  });

  return child;
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
process.on("exit", () => {
  for (const entry of children) {
    if (entry.child.pid && entry.child.exitCode === null) {
      killProcessTree(entry.child.pid);
    }
  }
});

// 1. Backend FastAPI
startProcess("backend FastAPI", pythonBin, [
  "-m",
  "uvicorn",
  "backend.main:app",
  "--host",
  "127.0.0.1",
  "--port",
  "8765",
  "--reload",
  "--reload-dir",
  "backend",
]);

// 2. Frontend Vite o Tauri dev (proceso principal: al cerrarse, mata todo el árbol)
const npmCmd = isWin ? "npm.cmd" : "npm";
if (withTauri) {
  startProcess("Tauri v2", npmCmd, ["run", "tauri", "dev"], { primary: true });
} else {
  startProcess("Vite", npmCmd, ["run", "dev:web"], { primary: true });
}
