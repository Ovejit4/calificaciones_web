// PR-01: varios usuarios consultando y filtrando el mantenedor (solo lectura).
// Requiere el servidor en http://127.0.0.1:8000 y las variables NUAM_RUT y NUAM_CLAVE.
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE = 'http://127.0.0.1:8000';

export const options = {
  vus: 20,
  duration: '1m',
  thresholds: {
    http_req_duration: ['p(95)<2000'], // umbral propuesto: confirmar con el equipo
    http_req_failed: ['rate<0.01'],
    checks: ['rate>0.99'],
  },
  noCookiesReset: true,
};

let conSesion = false;

export default function () {
  if (!conSesion) {
    http.get(`${BASE}/acceso/`);
    const token = http.cookieJar().cookiesForURL(BASE).csrftoken[0];
    const ingreso = http.post(`${BASE}/ingresar/`, {
      csrfmiddlewaretoken: token,
      rut: __ENV.NUAM_RUT,
      correo: '',
      contrasena: __ENV.NUAM_CLAVE,
    }, { redirects: 0 });
    conSesion = ingreso.status === 302 && !ingreso.headers.Location.includes('error');
    check(ingreso, { 'ingreso correcto': () => conSesion });
  }
  const lista = http.get(`${BASE}/calificaciones/`, { redirects: 0 });
  check(lista, { 'lista 200': (r) => r.status === 200 });
  const filtro = http.get(`${BASE}/calificaciones/?mercado=PRUEBA`, { redirects: 0 });
  check(filtro, { 'filtro 200': (r) => r.status === 200 });
  sleep(1);
}
