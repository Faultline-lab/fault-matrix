import net from "node:net";
import { spawn, execSync, type ChildProcessWithoutNullStreams } from "node:child_process";
import readline from "node:readline";
import { FM_REPO, PYTHON_ENV, getServerSpawnArgs } from "./env";

export interface ServerInstance {
  readonly url: string;
  readonly origin: string;
  readonly port: number;
  readonly token: string;
  stop: () => Promise<void>;
  restart: () => Promise<ServerInstance>;
}

export async function getFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const addr = srv.address();
      if (!addr || typeof addr === "string") {
        srv.close(() => reject(new Error("Unable to obtain free port address")));
        return;
      }
      const port = addr.port;
      srv.close((err) => {
        if (err) reject(err);
        else resolve(port);
      });
    });
    srv.on("error", reject);
  });
}

function killProcessTree(pid: number): void {
  try {
    if (process.platform === "win32") {
      execSync(`taskkill /pid ${pid} /T /F`, { stdio: "ignore" });
    } else {
      process.kill(-pid, "SIGKILL");
    }
  } catch {
    try {
      process.kill(pid, "SIGKILL");
    } catch {}
  }
}

async function launchServerProcess(
  resultsPath: string,
  port: number
): Promise<{
  child: ChildProcessWithoutNullStreams;
  url: string;
  origin: string;
  port: number;
  token: string;
}> {
  const [cmd, args] = getServerSpawnArgs(resultsPath, port);
  const child = spawn(cmd, args, {
    cwd: FM_REPO,
    env: PYTHON_ENV,
    stdio: ["ignore", "pipe", "pipe"],
  });

  let stderrLogs = "";
  child.stderr.on("data", (chunk) => {
    stderrLogs += chunk.toString("utf-8");
  });

  const rl = readline.createInterface({ input: child.stdout });

  const urlLine = await new Promise<string>((resolve, reject) => {
    let finished = false;

    const timer = setTimeout(() => {
      if (!finished) {
        finished = true;
        rl.close();
        if (child.pid) killProcessTree(child.pid);
        reject(
          new Error(
            `Timed out after 30 s waiting for fault-matrix serve to print URL line on port ${port}.\nStderr output:\n${stderrLogs}`
          )
        );
      }
    }, 30_000);

    child.on("error", (err) => {
      if (!finished) {
        finished = true;
        clearTimeout(timer);
        rl.close();
        reject(new Error(`Failed to spawn server process: ${err.message}`));
      }
    });

    child.on("exit", (code, signal) => {
      if (!finished) {
        finished = true;
        clearTimeout(timer);
        rl.close();
        reject(
          new Error(
            `Server process exited with code ${code} / signal ${signal} before printing URL.\nStderr output:\n${stderrLogs}`
          )
        );
      }
    });

    rl.on("line", (line) => {
      const trimmed = line.trim();
      if (trimmed.startsWith("http://127.0.0.1:") && trimmed.includes("?token=")) {
        if (!finished) {
          finished = true;
          clearTimeout(timer);
          resolve(trimmed);
        }
      }
    });
  });

  const parsed = new URL(urlLine);
  const token = parsed.searchParams.get("token") || "";

  return {
    child,
    url: urlLine,
    origin: parsed.origin,
    port: parseInt(parsed.port, 10),
    token,
  };
}

export async function startServer(resultsPath: string): Promise<ServerInstance> {
  let attempt = 0;
  let running: {
    child: ChildProcessWithoutNullStreams;
    url: string;
    origin: string;
    port: number;
    token: string;
  } | null = null;

  while (attempt < 3) {
    attempt++;
    const port = await getFreePort();
    try {
      running = await launchServerProcess(resultsPath, port);
      break;
    } catch (err: any) {
      if (attempt >= 3) {
        throw new Error(
          `Failed to bind and start fault-matrix serve after 3 attempts: ${err.message}`
        );
      }
      await new Promise((r) => setTimeout(r, 250));
    }
  }

  if (!running) {
    throw new Error("Unable to start server");
  }

  let currentChild: ChildProcessWithoutNullStreams | null = running.child;
  let currentUrl = running.url;
  let currentOrigin = running.origin;
  let currentPort = running.port;
  let currentToken = running.token;

  const stop = async (): Promise<void> => {
    if (currentChild && currentChild.pid) {
      killProcessTree(currentChild.pid);
      currentChild = null;
    }
  };

  const restart = async (): Promise<ServerInstance> => {
    // 1. Stop active process
    await stop();
    // Brief pause to allow the port to be freed
    await new Promise((r) => setTimeout(r, 300));

    // 2. Restart on the SAME port (retrying up to 3 times if OS is slow releasing socket)
    let restartAttempt = 0;
    while (restartAttempt < 3) {
      restartAttempt++;
      try {
        const restarted = await launchServerProcess(resultsPath, currentPort);
        currentChild = restarted.child;
        currentUrl = restarted.url;
        currentOrigin = restarted.origin;
        currentPort = restarted.port;
        currentToken = restarted.token;
        return instance;
      } catch (err: any) {
        if (restartAttempt >= 3) {
          throw new Error(
            `Failed to restart server on port ${currentPort}: ${err.message}`
          );
        }
        await new Promise((r) => setTimeout(r, 400));
      }
    }
    return instance;
  };

  const instance: ServerInstance = {
    get url() {
      return currentUrl;
    },
    get origin() {
      return currentOrigin;
    },
    get port() {
      return currentPort;
    },
    get token() {
      return currentToken;
    },
    stop,
    restart,
  };

  return instance;
}
