FROM apify/actor-python-playwright:3.12-1.64.0

COPY --chown=myuser:myuser requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Default fonts with Latin and Cyrillic instead of the Thai ones of the base image
COPY fonts.conf /etc/fonts/conf.d/52-default-fonts.conf
RUN fc-cache -f && fc-match sans-serif | grep -q Liberation

COPY --chown=myuser:myuser . ./
RUN python -m compileall -q src/

CMD ["python", "-m", "src"]
