# Samba AD DC desechable, solo para pruebas.
FROM debian:13-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    samba samba-ad-dc samba-ad-provision samba-dsdb-modules samba-vfs-modules python3-samba winbind \
    ldb-tools openssl python3-markdown python3-dnspython && rm -rf /var/lib/apt/lists/* && rm -f /etc/samba/smb.conf
# Sin privilegios no se pueden escribir las ACL de sysvol, que LDAP no necesita.
RUN printf "\ndef setsysvolacl(*a, **k): pass\n" >> /usr/lib/python3/dist-packages/samba/provision/__init__.py
COPY arranque.sh /arranque.sh
CMD ["bash", "/arranque.sh"]
