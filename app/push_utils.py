import json
import os
import threading

def _enviar_push_async(app, titulo, cuerpo, user_ids=(), admins=True, tag=None):
    with app.app_context():
        try:
            from pywebpush import webpush, WebPushException
            from app.models.push_subscription import PushSubscription
            from app.models.user import User
            from app import db

            vapid_private_key = os.environ.get('VAPID_PRIVATE_KEY', '')
            vapid_email = os.environ.get('VAPID_EMAIL', 'admin@example.com')

            if not vapid_private_key:
                return

            admin_ids = [u.id for u in User.activos().filter(
                db.or_(User.rol.in_(['admin', 'demo']), User.username == 'root')
            ).all()]

            subs = PushSubscription.query.filter(PushSubscription.user_id.in_({*admin_ids, *user_ids} if admins else set(user_ids) - set(admin_ids))).all()
            if not subs:
                return

            payload = json.dumps({'title': titulo, 'body': cuerpo, **({'tag': tag} if tag else {})})
            stale = []

            for sub in subs:
                try:
                    webpush(
                        subscription_info={
                            'endpoint': sub.endpoint,
                            'keys': {'p256dh': sub.p256dh, 'auth': sub.auth}
                        },
                        data=payload,
                        vapid_private_key=vapid_private_key,
                        vapid_claims={'sub': f'mailto:{vapid_email}'},
                        timeout=4
                    )
                except WebPushException as e:
                    if e.response is not None and e.response.status_code in (404, 410):
                        stale.append(sub.id)
                except Exception:
                    pass

            if stale:
                PushSubscription.query.filter(PushSubscription.id.in_(stale)).delete()
                db.session.commit()

        except Exception:
            pass

def enviar_push_novedades(titulo, cuerpo, user_ids=(), admins=True, tag=None):
    """A los administradores y, además, a user_ids. Con admins=False, solo a los user_ids que no son administradores.
    tag: dos avisos con el mismo se muestran como uno solo."""
    from flask import current_app
    try:
        app = current_app._get_current_object()
        threading.Thread(target=_enviar_push_async, args=(app, titulo, cuerpo, user_ids, admins, tag), daemon=True).start()
    except Exception:
        pass

