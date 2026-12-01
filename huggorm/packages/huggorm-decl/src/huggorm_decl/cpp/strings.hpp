#pragma once

/**
 * Text as Nix holds it: bytes, cast to and from `str` with
 * `surrogateescape`, as Python's `os` casts a file name. Every byte
 * string Nix holds becomes a `str` and comes back as the same bytes.
 *
 * nanobind's own casters (`<nanobind/stl/string.h>`, `string_view.h`)
 * decode strict UTF-8, so an accessor raised on a byte Nix accepted: an
 * environment variable, a query parameter, a store path name
 * (nixidae/nixidae#1711). The `STRING` and `StrView` declarations name
 * this header in their place.
 *
 * TRAP: a unit that includes nanobind's string casters as well defines
 * the specialisation twice and fails to compile, which is the good
 * case. A unit with neither compiles, and nanobind then treats
 * `std::string` as a bound class and fails the call at run time. The
 * build refuses a source that includes nanobind's (`strings_gate`).
 *
 * Valid UTF-8 takes nanobind's path: `PyUnicode_AsUTF8AndSize` is cached
 * on the `str`, so a view needs no copy. Only a `str` holding escaped
 * bytes is encoded, and a view keeps that copy on the call's cleanup
 * list.
 */

#include <Python.h>
#include <nanobind/nanobind.h>

#include <string>
#include <string_view>

namespace huggorm {

/** The bytes of `src`, with `surrogateescape`: a new reference, or null when it holds a lone surrogate. */
inline PyObject * escaped_bytes(PyObject * src) noexcept
{
    PyObject * bytes = PyUnicode_AsEncodedString(src, "utf-8", "surrogateescape");
    if (!bytes)
        PyErr_Clear();
    return bytes;
}

/** `str` of the bytes Nix holds. */
inline PyObject * decode_bytes(const char * data, size_t size) noexcept
{
    return PyUnicode_DecodeUTF8(data, (Py_ssize_t) size, "surrogateescape");
}

}  // namespace huggorm

NAMESPACE_BEGIN(NB_NAMESPACE)
NAMESPACE_BEGIN(detail)

template <> struct type_caster<std::string> {
    NB_TYPE_CASTER(std::string, const_name("str"))

    bool from_python(handle src, uint8_t, cleanup_list *) noexcept {
        if (!PyUnicode_Check(src.ptr()))
            return false;
        Py_ssize_t size;
        if (const char * text = PyUnicode_AsUTF8AndSize(src.ptr(), &size)) {
            value = std::string(text, (size_t) size);
            return true;
        }
        PyErr_Clear();
        PyObject * bytes = huggorm::escaped_bytes(src.ptr());
        if (!bytes)
            return false;
        value = std::string(PyBytes_AS_STRING(bytes), (size_t) PyBytes_GET_SIZE(bytes));
        Py_DECREF(bytes);
        return true;
    }

    static handle from_cpp(const std::string & value, rv_policy, cleanup_list *) noexcept {
        return huggorm::decode_bytes(value.data(), value.size());
    }
};

template <> struct type_caster<std::string_view> {
    NB_TYPE_CASTER(std::string_view, const_name("str"))

    bool from_python(handle src, uint8_t, cleanup_list * cleanup) noexcept {
        if (!PyUnicode_Check(src.ptr()))
            return false;
        Py_ssize_t size;
        if (const char * text = PyUnicode_AsUTF8AndSize(src.ptr(), &size)) {
            value = std::string_view(text, (size_t) size);
            return true;
        }
        PyErr_Clear();
        // The view points into the copy, so the copy lives as long as the call.
        if (!cleanup)
            return false;
        PyObject * bytes = huggorm::escaped_bytes(src.ptr());
        if (!bytes)
            return false;
        cleanup->append(bytes);
        value = std::string_view(PyBytes_AS_STRING(bytes), (size_t) PyBytes_GET_SIZE(bytes));
        return true;
    }

    static handle from_cpp(std::string_view value, rv_policy, cleanup_list *) noexcept {
        return huggorm::decode_bytes(value.data(), value.size());
    }
};

NAMESPACE_END(detail)
NAMESPACE_END(NB_NAMESPACE)
