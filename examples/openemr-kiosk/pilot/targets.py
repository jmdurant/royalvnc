"""Resolve maintenance targets only from the retained site's assigned desktops."""

from pilot import manager


def assignments(site):
    if site.assignment != "https" or site.application:
        raise ValueError("Use the commissioned HTTPS site")
    desks = manager.directory(
        manager.CONFIG / "assignments", site.assigned("workspace")
    )
    members = site.require_assignments(desks)
    return {member.desktop: (member, desks[key]) for key, member in members.items()}


def select(site, label):
    if label is None:
        if site.additional_desktops:
            raise ValueError("Specify --desktop on a multi-desktop site")
        label = site.desktop
    for member in site.profiles():
        if member.desktop == label:
            return member
    raise ValueError("Unknown desktop label")


def resolve(site, label, *, expected=None):
    """Never select by user, array position, caller-supplied address or VM number."""
    member = select(site, label)
    _, desk = assignments(site)[member.desktop]
    if expected is not None and desk != expected:
        raise ValueError("Desktop assignment changed")
    provider, desk = manager.checked_provider(member, desk)
    return member, provider, desk
