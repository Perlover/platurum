import os

from pythonforandroid.recipes.pyjnius import PyjniusRecipe
from pythonforandroid.util import load_source, HashPinnedDependency

util = load_source('util', os.path.join(os.path.dirname(os.path.dirname(__file__)), 'util.py'))


assert PyjniusRecipe._version == "1.7.0"
assert PyjniusRecipe.depends == [('genericndkbuild', 'sdl2', 'sdl3', 'qt6'), 'six', 'python3'], PyjniusRecipe.depends
assert PyjniusRecipe.python_depends == []
# the upstream patches (applied first, unchanged): the Cython switch and the three JNIEnv getters, each with its condition
assert [p if isinstance(p, str) else p[0] for p in PyjniusRecipe.patches] == [
    'use_cython.patch', 'genericndkbuild_jnienv_getter.patch', 'sdl3_jnienv_getter.patch', 'qt6_jnienv_getter.patch'
], PyjniusRecipe.patches


class PyjniusRecipePinned(util.InheritedRecipeMixin, PyjniusRecipe):
    hostpython_prerequisites = [
        HashPinnedDependency(package="setuptools==80.9.0",
                             hashes=['sha256:062d34222ad13e0cc312a4c02d73f059e86a4acbfbdea8f8f76b28c99f306922']),
        HashPinnedDependency(package="wheel==0.45.1",
                             hashes=['sha256:708e7481cc80179af0e556bbf0cc00b8444c7321e2700b8d8580231d13017248']),
        HashPinnedDependency(package="Cython==3.1.8",
                             hashes=['sha256:282b3c8e6abc3fea421919e862e898ffdd86fc0796009bdb5ffdf8211413219f'])
    ]

    sha512sum = "a192c30ef87ca9601455976feb49f03dfdb8e1bf2545744a7b771a6d0930a56b334c7a2a39d30fb8855c070f16e4673dc5ff6920b04a6155ab5f9247b271df76"

    # Platurum (BR-426): pyjnius 1.7.0 binds an instance method by writing the receiver onto the method descriptor that
    # every proxy of the class shares, in every thread (jnius_export_class.pxi, «XXX FIXME»); two threads calling one
    # method on two objects then run with each other's receiver, possibly a deleted reference (the native crash of
    # v56 during a payment: the channel backup writes its places on parallel threads). The patch returns bound copies
    # and adds the marker PLATURUM_BOUND_METHODS, which the build scripts look for in the packed jnius.so. An ABSOLUTE
    # path: p4a looks a relative patch up in its own recipe folder (util.InheritedRecipeMixin.get_recipe_dir).
    # A cache that already holds a pyjnius build does not read this list: see the build scripts' bound_methods check.
    patches = PyjniusRecipe.patches + [
        os.path.join(os.path.dirname(__file__), "patches", "bound-methods.patch"),
    ]


recipe = PyjniusRecipePinned()
