# -*- coding: utf-8 -*-
"""Alta/baja/listado de usuarios de Analítica DelPro.

Lo mismo se hace desde la web, en ⚙ Configuración › 👥 Usuarios. Esto queda para
el primer administrador, o por si nadie puede entrar.

Uso:
    python gestionar_usuarios.py crear <usuario> <superadmin|admin|operario|checklist|revision> [todos|tambo1,tambo2]
    python gestionar_usuarios.py eliminar <usuario>
    python gestionar_usuarios.py listar

Sin el último dato, un usuario nuevo ve todos los tambos (un «admin» así es el
superadministrador) y uno que ya estaba conserva los que tenía.

La contraseña se pide de forma OCULTA (no se ve en pantalla ni queda en el
historial de la terminal). Nunca se escribe en ningún archivo de código.
"""
import getpass
import sys

import auth
import tambos


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    accion = sys.argv[1]

    if accion == "crear":
        if len(sys.argv) not in (4, 5):
            print("Uso: python gestionar_usuarios.py crear <usuario> "
                  f"<{'|'.join(auth.ROLES)}> [todos|tambo1,tambo2]")
            return
        usuario, rol = sys.argv[2], sys.argv[3]
        if rol not in auth.ROLES:
            print(f"Rol inválido: {rol} (opciones: {', '.join(auth.ROLES)})")
            return
        lista = auth.SIN_CAMBIO
        if len(sys.argv) == 5:
            lista = None if sys.argv[4] == "todos" else [t for t in sys.argv[4].split(",") if t]
            if lista is not None and not (lista and all(tambos.existe(t) for t in lista)):
                print(f"Tambos inválidos: {sys.argv[4]} (opciones: todos, {', '.join(tambos.ids(incluir_bajas=True))})")
                return
        password = getpass.getpass("Contraseña: ")
        confirmar = getpass.getpass("Repetí la contraseña: ")
        if not password:
            print("La contraseña no puede estar vacía.")
            return
        if password != confirmar:
            print("Las contraseñas no coinciden.")
            return
        auth.crear_o_actualizar(usuario, password, rol, lista)
        print(f"Usuario '{usuario}' ({rol}) guardado.")

    elif accion == "eliminar":
        if len(sys.argv) != 3:
            print("Uso: python gestionar_usuarios.py eliminar <usuario>")
            return
        auth.eliminar(sys.argv[2])
        print(f"Usuario '{sys.argv[2]}' eliminado (si existía).")

    elif accion == "listar":
        usuarios = auth.listar()
        if not usuarios:
            print("Todavía no hay usuarios creados.")
        for u in usuarios:
            lista = "todos los tambos" if u["tambos"] is None else ", ".join(u["tambos"]) or "ningún tambo"
            print(f"  {u['usuario']}  ({u['rol']}; {lista}){'' if u['activo'] else '  -- de baja'}")

    else:
        print(__doc__)


if __name__ == "__main__":
    main()
