FROM apify/actor-python:3.12

USER root
COPY fonts/keep_fonts.sh /tmp/keep_fonts.sh
# LibreOffice (Writer, Calc, Impress, Draw) and metric-compatible fonts so Office layouts keep their line breaks:
# Carlito = Calibri, Caladea = Cambria, Liberation = Arial/Times/Courier; DejaVu and Noto cover Cyrillic and more
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui libreoffice-draw-nogui \
      fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation fonts-liberation2 fonts-dejavu-core fonts-dejavu-extra \
      fonts-noto-core fonts-lato fonts-urw-base35 fonts-liberation-sans-narrow \
 && rm -f /etc/fonts/conf.d/*urw-* \
 && sh /tmp/keep_fonts.sh /usr/share/fonts \
 && rm -rf /var/lib/apt/lists/*
# What to print instead of Aptos, Segoe UI, Trebuchet and other fonts that are not free
COPY fonts/office.conf /etc/fonts/conf.d/29-office.conf
COPY fonts/arabic.conf /etc/fonts/arabic.conf
RUN fc-cache -f && FONTCONFIG_FILE=/etc/fonts/arabic.conf fc-cache -f \
 && FONTCONFIG_FILE=/etc/fonts/arabic.conf fc-list ':charset=628' family | grep -q 'Noto Naskh Arabic' \
 && ! FONTCONFIG_FILE=/etc/fonts/arabic.conf fc-list ':charset=628' family | grep -q DejaVu \
 && cd /usr/src && fc-match "Aptos" | grep -q Lato && fc-match "Book Antiqua" | grep -q P052 \
 && fc-match "Verdana" | grep -q Condensed && fc-match "Helvetica" | grep -q Liberation && fc-match "Times" | grep -q Liberation \
 && ! fc-list | grep -qiE 'DejaVuMathTeXGyre|Nimbus|StandardSymbolsPS|D050000L|Z003|DejaVuSerif-.*Italic'
USER myuser

COPY --chown=myuser:myuser requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=myuser:myuser . ./
RUN python -m compileall -q src/

CMD ["python", "-m", "src"]
