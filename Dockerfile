FROM nousresearch/hermes-agent:stable

# Sanitized office-agent profile. It is copied to /opt/seed at build time and
# materialised into the /opt/data volume on first boot (see seed-and-run.sh),
# because a bind-mounted volume would hide anything baked into /opt/data.
COPY --chown=hermes:hermes seed/ /opt/seed/
COPY seed-and-run.sh /usr/local/bin/seed-and-run.sh

RUN chmod 0755 /usr/local/bin/seed-and-run.sh

# The web dashboard is optional and off unless HERMES_DASHBOARD=1 is set as a
# service variable; it needs HERMES_DASHBOARD_PORT=9119 as the public target
# port and one auth provider, or it fails closed on a non-loopback bind.
ENV HERMES_DASHBOARD_HOST=0.0.0.0 \
    HERMES_DASHBOARD_PORT=9119

# Keep the image's dispatcher for actual execution; this wrapper only seeds
# first-boot state and then execs it unchanged.
ENTRYPOINT ["/usr/local/bin/seed-and-run.sh"]
CMD ["gateway", "run"]
