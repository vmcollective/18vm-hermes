# Hermes Agent voor 18VM, op Railway.
#
# Bouwt op het officiële image van Nous Research. Alles wat Hermes bewaart
# (geheugen, sessies, planning, .env, config) staat op het volume /opt/data.
# Wat in deze repo staat (SOUL.md, eigen skills, instellingen) wordt bij elke
# start opnieuw naar het volume gezet: de repo is de bron van waarheid.
FROM nousresearch/hermes-agent:stable

USER root

# Onze eigen bestanden: identiteit, skills en het opstartscript.
COPY managed/ /opt/18vm/managed/
COPY --chmod=0755 docker/03-18vm-setup /etc/cont-init.d/03-18vm-setup

# Geen eigen ENTRYPOINT: /init van het basisimage moet PID 1 blijven.
CMD ["gateway", "run"]
