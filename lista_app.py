# -*- coding: utf-8 -*-
"""La Lista — launcher de ventana en PC (PC).

Doble clic en "La Lista" (acceso del escritorio o exe) = sync pull -> motor local
sin ventanas -> VENTANA propia de app (perfil aislado). Al cerrar la ventana:
sync push y el proceso termina. Sin consolas que parpadeen."""
import os
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000 if os.name == 'nt' else 0

VPN_CANDIDATES = [
    r'C:\Program Files\OpenVPN\bin\openvpn.exe',
    r'C:\Program Files (x86)\OpenVPN\bin\openvpn.exe',
]
VPN_CONFIGS = [
    r'C:\Program Files\OpenVPN\config\LaLista\casa.ovpn',
    r'casa.ovpn',
]


def lan_ok(timeout=1.5):
    """En casa si el router SMB o la API local responden."""
    for host, port in (('192.168.1.1', 445), ('192.168.1.2', 8802)):
        s = socket.socket()
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            return True
        except OSError:
            pass
        finally:
            s.close()
    return False


def vpn_start():
    """Levanta OpenVPN con el perfil de casa. Devuelve Popen o None."""
    exe = next((p for p in VPN_CANDIDATES if os.path.exists(p)), None)
    cfg = next((p for p in VPN_CONFIGS if os.path.exists(p)), None)
    if not exe or not cfg:
        return None
    try:
        return subprocess.Popen([exe, '--config', cfg],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=NO_WINDOW)
    except OSError:
        return None


def vpn_wait_up(proc, seconds=25):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if lan_ok():
            return True
        time.sleep(1.5)
    return False


def vpn_stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def run_sync(action):
    try:
        subprocess.run([sys.executable, os.path.join(ROOT, 'sync.py'), action],
                       timeout=90, capture_output=True, creationflags=NO_WINDOW)
    except Exception:
        pass  # sin USB: la copia local sigue valiendo; otro cierre reintenta


def pick_port():
    for p in (8802, 8811, 8812, 8813, 8814, 8821):
        s = socket.socket()
        try:
            s.bind(('127.0.0.1', p))
            return p
        except OSError:
            pass
        finally:
            s.close()
    return 8802


def find_browser():
    for c in (
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
    ):
        if os.path.exists(c):
            return c
    return None


def profile_windows(name):
    """Numero de procesos del navegador vivos usando el perfil de La Lista."""
    cmd = ("$ErrorActionPreference='SilentlyContinue';"
           "(Get-CimInstance Win32_Process -Filter \"Name='" + name + ".exe'\")"
           " | Where-Object { $_.CommandLine -like '*la-lista-window*' }"
           " | Measure-Object | Select-Object -ExpandProperty Count")
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                           capture_output=True, text=True, timeout=15,
                           creationflags=NO_WINDOW)
        return int((r.stdout or '0').strip() or 0)
    except Exception:
        return 1  # duda -> asumir vivo


def main():
    vpn = None
    if not lan_ok():
        vpn = vpn_start()
        if vpn and not vpn_wait_up(vpn):
            pass  # sin tunel: sync intentara y la copia local sigue valiendo
    run_sync('pull')
    # novedades (F13): motor en segundo plano, no bloquea la apertura
    try:
        subprocess.Popen([sys.executable, os.path.join(ROOT, 'notify.py')],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=NO_WINDOW)
    except OSError:
        pass
    port = pick_port()
    api = os.path.join(ROOT, 'app')
    env = dict(os.environ, LA_LISTA_DB=os.path.join(ROOT, 'la-lista.db'), LA_LISTA_SYNC='1')
    server = subprocess.Popen(
        [sys.executable, '-m', 'uvicorn', 'app:app', '--app-dir', api,
         '--host', '127.0.0.1', '--port', str(port)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=NO_WINDOW)
    try:
        deadline = time.time() + 12
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=2).read()
                break
            except Exception:
                time.sleep(0.4)

        browser = find_browser()
        if not browser:
            os.startfile(f'http://127.0.0.1:{port}')
            return
        name = os.path.splitext(os.path.basename(browser))[0]
        prof = os.path.join(os.environ.get('LOCALAPPDATA', ROOT), 'la-lista-window')
        subprocess.Popen([browser, f'--app=http://127.0.0.1:{port}',
                          f'--user-data-dir={prof}', '--no-first-run',
                          '--no-default-browser-check'], creationflags=NO_WINDOW)
        appeared = False
        zeros = 0
        t0 = time.time()
        while True:
            n = profile_windows(name)
            if n > 0:
                appeared = True
                zeros = 0
            elif appeared:
                zeros += 1
                if zeros >= 2:
                    break          # ventana cerrada del todo
            elif time.time() - t0 > 40:
                break              # no llego a abrir: no esperar eternamente
            time.sleep(1.5)
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except Exception:
            server.kill()
    run_sync('push')
    if vpn:
        vpn_stop(vpn)


if __name__ == '__main__':
    main()
