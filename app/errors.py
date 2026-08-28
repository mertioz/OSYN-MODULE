class OSYNError(Exception):
    """Base des erreurs applicatives controlables OSYN."""


class TransportError(OSYNError):
    """Erreur generique d'un transport OSYN."""


class TransportUnavailableError(TransportError):
    """Transport ou dependance indisponible."""


class TransportTimeoutError(TransportError):
    """Expiration d'une operation de transport."""


class TransportConnectionError(TransportError):
    """Echec d'ouverture ou de connexion."""


class ProtocolError(OSYNError):
    """Erreur generique du protocole OSYN."""


class ProtocolValidationError(ProtocolError):
    """Message structurellement invalide."""


class ProtocolVersionError(ProtocolValidationError):
    """Version de protocole non prise en charge."""


class ProtocolSizeError(ProtocolError):
    """Message depassant la limite autorisee."""
