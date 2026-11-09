FROM nousresearch/hermes-agent:stable

# Sanitized office-agent profile. It is copied to /opt/seed at build time and
# materialised into the /opt/data volume on first boot (see seed-and-run.sh),
# because a bind-mounted volume would hide anything baked into /opt/data.
COPY --chown=hermes:hermes seed/ /opt/seed/
COPY seed-and-run.sh /usr/local/bin/seed-and-run.sh

RUN chmod 0755 /usr/local/bin/seed-and-run.sh

# Keep the image's dispatcher for actual execution; this wrapper only seeds
# first-boot state and then execs it unchanged.
ENTRYPOINT ["/usr/local/bin/seed-and-run.sh"]
CMD ["gateway", "run"]
