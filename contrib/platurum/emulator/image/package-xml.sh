#!/bin/sh
# Platurum (BR-460): write the package.xml of ONE SDK package unpacked by unpack.sh, with no network. sdkmanager writes
# this file when it installs a package; the recipe does not use sdkmanager (it would resolve «latest»), and without the
# file avdmanager does not know the system image («Package path is not valid»). The fields are those of the package's
# entry in Google's index (repository2-3.xml, sys-img/google_apis/sys-img2-3.xml), the licence text left out.
# usage: package-xml.sh <package path> <revision> <display name>                       a generic package
#        package-xml.sh <package path> <revision> <display name> <api> <extension level> <tag id> <tag display> <abi>
set -eu
pkg=$1; rev=$2; name=$3
SDK=${PLATURUM_SDK:-/opt/android/android-sdk}
dir=$SDK/$(echo "$pkg" | tr ';' '/')
[ -f "$dir/source.properties" ] || { echo "package-xml: $dir holds no unpacked package" >&2; exit 1; }
got=$(sed -n 's/^Pkg\.Revision=//p' "$dir/source.properties" | tr -d '\r')
[ "$got" = "$rev" ] || { echo "package-xml: $pkg is revision '$got', the recipe says '$rev'" >&2; exit 1; }
revision=$(echo "$rev" | awk -F. '{ printf "<major>%s</major>", $1; if (NF > 1) printf "<minor>%s</minor>", $2;
                                     if (NF > 2) printf "<micro>%s</micro>", $3 }')
if [ $# -eq 3 ]; then
    details='<type-details xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="ns5:genericDetailsType"/>'
else
    # avdmanager refuses a system image without its ABI lists (SystemImage: «null»): native and translated, as the image's
    # own build.prop names them (ro.system.product.cpu.abilist: the native ABI first, the ones it translates after it)
    list=$(sed -n 's/^ro\.system\.product\.cpu\.abilist=//p' "$dir/build.prop" | tr -d '\r')
    [ "${list%%,*}" = "$8" ] || { echo "package-xml: $pkg's build.prop lists ABIs '$list', not $8 first" >&2; exit 1; }
    translated=""
    for t in $(echo "${list#"$8"}" | tr ',' ' '); do translated="$translated<translatedAbis>$t</translatedAbis>"; done
    details="<type-details xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\" xsi:type=\"ns12:sysImgDetailsType\"><api-level>$4</api-level><extension-level>$5</extension-level><base-extension>true</base-extension><tag><id>$6</id><display>$7</display></tag><vendor><id>google</id><display>Google Inc.</display></vendor><abi>$8</abi><abis>$8</abis>$translated</type-details>"
fi
cat > "$dir/package.xml" <<EOF
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<ns2:repository xmlns:ns2="http://schemas.android.com/repository/android/common/02" xmlns:ns5="http://schemas.android.com/repository/android/generic/02" xmlns:ns12="http://schemas.android.com/sdk/android/repo/sys-img2/04">
<localPackage path="$pkg" obsolete="false">$details<revision>$revision</revision><display-name>$name</display-name></localPackage>
</ns2:repository>
EOF
chmod a+r "$dir/package.xml"
echo "package.xml of $pkg revision $rev"
