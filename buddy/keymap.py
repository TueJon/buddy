"""Resolve text to physical keys using the configured XKB layout."""

from ctypes import CDLL, POINTER, Structure, byref, c_char_p, c_uint, c_void_p


class Names(Structure):
    _fields_ = [
        (name, c_char_p) for name in ("rules", "model", "layout", "variant", "options")
    ]


def keys(layout):
    lib = CDLL("libxkbcommon.so.0")

    def bind(name, result, *args):
        f = getattr(lib, "xkb_" + name)
        f.restype, f.argtypes = result, args
        return f

    name, _, variant = layout.partition("+")
    spec = Names(None, None, name.encode(), variant.encode(), None)
    ctx = bind("context_new", c_void_p, c_uint)(0)
    if not ctx:
        raise RuntimeError("XKB initialization failed")
    try:
        table = bind(
            "keymap_new_from_names", c_void_p, c_void_p, POINTER(Names), c_uint
        )(ctx, byref(spec), 0)
        if not table:
            raise ValueError("Invalid keyboard layout")
        try:
            symbols = bind(
                "keymap_key_get_syms_by_level",
                c_uint,
                c_void_p,
                c_uint,
                c_uint,
                c_uint,
                POINTER(POINTER(c_uint)),
            )
            unicode = bind("keysym_to_utf32", c_uint, c_uint)
            result = {}
            for level, mods in enumerate([(), (42,), (100,), (100, 42)]):
                for code in [
                    *range(2, 14),
                    *range(16, 28),
                    *range(30, 42),
                    *range(43, 54),
                    57,
                    86,
                ]:
                    ptr = POINTER(c_uint)()
                    if symbols(table, code + 8, 0, level, byref(ptr)) == 1:
                        value = unicode(ptr[0])
                        if value >= 32:
                            result.setdefault(chr(value), (*mods, code))
            return result
        finally:
            bind("keymap_unref", None, c_void_p)(table)
    finally:
        bind("context_unref", None, c_void_p)(ctx)
