#include "registered_frame.h"

int mlv2_frame_attach(struct mlv2_frame_slot *s, const struct mlv2_frame_listener *l) {
    if (!s || !l || !l->ctx || !l->submit || !l->poll || !l->stop) return -1;
    if (s->listener.ctx || s->active || s->pending) return MLV2_FRAME_BUSY;
    s->listener = *l;
    return 0;
}

int mlv2_frame_registered(struct mlv2_frame_slot *s, uint32_t shot, uint32_t pool_uid) {
    if (!s || !s->listener.ctx) return MLV2_FRAME_IDLE;
    if (s->active || s->pending) return MLV2_FRAME_BUSY;
    s->active = 1;
    int result = s->listener.submit(s->listener.ctx, shot, pool_uid);
    s->pending = result == MLV2_FRAME_PENDING;
    s->active = 0;
    return result;
}

int mlv2_frame_poll(struct mlv2_frame_slot *s) {
    if (!s || !s->listener.ctx) return MLV2_FRAME_IDLE;
    if (s->active) return MLV2_FRAME_BUSY;
    if (!s->pending) return MLV2_FRAME_IDLE;
    s->active = 1;
    int result = s->listener.poll(s->listener.ctx);
    if (result != MLV2_FRAME_PENDING && result != MLV2_FRAME_BUSY) s->pending = 0;
    s->active = 0;
    return result;
}

int mlv2_frame_detach(struct mlv2_frame_slot *s, void *owner) {
    if (!s || !owner || s->listener.ctx != owner) return -1;
    if (s->active || s->pending) return MLV2_FRAME_BUSY;
    s->active = 1;
    int result = s->listener.stop(owner);
    if (!result) {
        s->listener.ctx = 0;
        s->listener.submit = 0;
        s->listener.poll = 0;
        s->listener.stop = 0;
    }
    s->active = 0;
    return result;
}
