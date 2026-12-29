#!/bin/sh
# Leaves of two packages only what fonts/office.conf names: P052, C059, URW Bookman and URW Gothic of urw-base35, and the condensed sans of
# dejavu-extra. The other fonts would take over Helvetica, Times and signs in formulas. The files are deleted, because <rejectfont> with a
# relative path depends on the current directory of the program.
set -e
find "$1" -path '*/X11/Type1/*' ! -type d -delete        # the same URW fonts once more, in the old format
find "$1" -path '*urw-base35*' \( -type f -o -type l \) ! -name 'P052*.otf' ! -name 'C059*.otf' ! -name 'URWBookman*.otf' ! -name 'URWGothic*.otf' -delete
find "$1" -path '*dejavu*' -name '*.ttf' ! -name 'DejaVuSansCondensed*' ! -name 'DejaVuSans.ttf' ! -name 'DejaVuSans-Bold.ttf' \
     ! -name 'DejaVuSansMono.ttf' ! -name 'DejaVuSansMono-Bold.ttf' ! -name 'DejaVuSerif.ttf' ! -name 'DejaVuSerif-Bold.ttf' -delete
