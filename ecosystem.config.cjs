// pm2 config for running StewTrader on a Mac (e.g. Saturn) where the MT5 app
// is already open. Adjust WINE/WINEPREFIX to the paths printed by
// scripts/setup-macos-bridge.sh.
//
//   pm2 start ecosystem.config.cjs && pm2 save

const HOME = process.env.HOME;
const WINE = process.env.MT5_WINE || "/Applications/MetaTrader 5.app/Contents/SharedSupport/wine/bin/wine";
const WINEPREFIX = process.env.MT5_WINEPREFIX || `${HOME}/Library/Application Support/net.metaquotes.wine.metatrader5`;

module.exports = {
  apps: [
    {
      name: "mt5-bridge",
      script: WINE,
      args: ["python.exe", "-m", "mt5linux", "--host", "0.0.0.0", "-p", "8001", "python.exe"],
      env: { WINEPREFIX },
      autorestart: true,
      max_restarts: 20,
      restart_delay: 5000,
    },
    {
      name: "stewtrader",
      script: "python3",
      args: ["-m", "uvicorn", "stewtrader.server:app", "--host", "127.0.0.1", "--port", "8080"],
      cwd: __dirname,
      autorestart: true,
      restart_delay: 3000,
    },
  ],
};
