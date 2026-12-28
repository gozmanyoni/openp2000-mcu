/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Yoni Gozman
 *
 * Car data for the P2000, BMW CIC v3.8 (build 05): passes on the CAN messages Linux asks for, as they are,
 * over the serial link there already is. It knows nothing of what they mean. PROTOCOL.md has the format.
 * Nothing is ever added to or changed on the car's bus. If Linux asks, single buttons are shown to the CIC as
 * not pressed while our picture is on the screen; that ends by itself within 10 s. Own code and data only; the stock functions are
 * called at their v3.8 addresses.
 *
 * Linux -> MCU  16/C1  format, slots in all, first slot, then for each: key (4), interval (1), mask (1), value (1)
 * Linux -> MCU  16/C0  format, for how many seconds (0 stops it)
 * Linux -> MCU  16/C2  format, rules in all, first rule, then for each: key (4), byte and what to do (1), mask (1), at rest (1)
 * Linux -> MCU  16/C3  format, for how many seconds, 10 at most (0 stops it)
 * MCU -> Linux  16/41  what this application can do, once after each 13/59 (Linux says it is ready)
 * MCU -> Linux  16/42  format, then up to four of: key (4), age in s (1), length (1), bytes (length)
 * MCU -> Linux  16/43  format, rules, one bit for each that is down, how often each was pressed (1 each) */
#include <stdint.h>
typedef struct { uint32_t id, ext; uint8_t ide, rtr, dlc, d[8], fmi; } __attribute__((packed)) frame_t;
#define F(a,t) ((t)((a)|1))
#define stock_rx     F(0x08006b18, void(*)(frame_t*))
#define stock_rx2    F(0x08006f7a, void(*)(frame_t*))
#define stock_init   F(0x080070d6, void(*)(void))
#define stock_events F(0x08005fa4, void(*)(void))
#define stock_cmd    F(0x0800618c, void(*)(uint8_t*,int))
#define stock_send   F(0x080060d4, int(*)(uint8_t*))
#define stock_xor    F(0x080060b4, uint32_t(*)(uint8_t*,uint32_t))
#define TX_BUSY (*(volatile uint8_t*)(0x200026c8+0xfc))
#define READY   (*(volatile uint8_t*)0x20000010)
#define TICK50  (*(volatile uint8_t*)0x2000000d)   /* 2 ms count the main loop resets at 50 */
#define OURS    (*(volatile uint32_t*)0x4001100c&1<<7)   /* PC7: our picture is on the screen, not the car's */
#define LOCK    __asm__ volatile("cpsid i":::"memory")
#define UNLOCK  __asm__ volatile("cpsie i":::"memory")
enum { FORMAT=2, MINOR=1, BUILD=5, SLOTS=32, RULES=8, HOLD=0x80, LONGEST=10, BUSES=2,
  PAYLOAD=57,        /* the stock send buffer has 64 bytes; 7 of them are the frame's own */
  AGAIN=50 };        /* what does not come any more is told again this often, in 0.1 s, with its age */
/* A message Linux asked for; behind those, the rules for buttons, which use the second names. */
typedef struct { volatile uint32_t key; volatile uint16_t age;
  union { volatile uint8_t every, at; };           /* at: which byte, and HOLD */
  volatile uint8_t mask;
  union { volatile uint8_t value, rest; };         /* rest: the bits of mask when the button is not pressed */
  union { volatile uint8_t seen, down; };
  union { volatile uint8_t fresh, count; };
  volatile uint8_t len, d[8]; uint8_t since; } slot_t;
enum { UP, PASSED, HELD, COUNTED };                 /* down: a press is one of these from its start to its end */
typedef struct { slot_t slot[SLOTS+RULES]; volatile uint16_t left; volatile uint8_t slots, rules, hold, tell; uint8_t last, hello, due, turn; } state_t;
#define S (*(state_t*)0x20004000)                  /* above the stock stack top 0x20003ff8 */

__attribute__((used,section(".h.init"))) void hook_init(void){
  uint32_t *p=(uint32_t*)&S; for(unsigned i=0;i<(sizeof(state_t)+3)/4;i++) ((volatile uint32_t*)p)[i]=0;
  stock_init(); }

/* in the CAN interrupts, before the stock handler; each bus has its own keys, so the two never write the same slot */
static __attribute__((noinline)) void hear(frame_t *f,uint32_t bus){
  int n=f->dlc; if(f->rtr||n>8) return;
  uint32_t key=(f->ide?0x80000000|f->ext:f->id)|bus<<29;
  for(slot_t *s=S.slot,*e=s+S.slots;s<e;s++){
    if(s->key!=key || (s->mask && (!n || (f->d[0]&s->mask)!=s->value))) continue;
    for(int i=0;i<n;i++) s->d[i]=f->d[i];
    s->len=n; s->age=0; s->seen=s->fresh=1; } }
/* A button of the car, on its way to the CIC: counted, and shown as not pressed if Linux asked for that. */
static __attribute__((noinline)) void hold(frame_t *f){
  if(f->rtr||f->ide||f->dlc>8) return;
  for(slot_t *r=S.slot+SLOTS,*e=r+S.rules;r<e;r++){
    int i=r->at&7, mask=r->mask, rest=r->rest; if(r->key!=f->id||i>=f->dlc) continue;
    int now=r->down, v=f->d[i];
    if((v&mask)==rest){ if(now){ r->down=UP; S.tell=1; } continue; }
    if(!now){
      now=!S.hold?PASSED : !(r->at&HOLD)?COUNTED : READY==1&&OURS?HELD : PASSED;
      r->down=now; if(now!=PASSED){ r->count++; S.tell=1; } }
    if(now==HELD) f->d[i]=(v&~mask)|rest; } }
__attribute__((used,section(".h.rx"))) void hook_rx(frame_t *f){ hear(f,0); hold(f); stock_rx(f); }
__attribute__((used,section(".h.rx2"))) void hook_rx2(frame_t *f){ hear(f,1); stock_rx2(f); }

/* once per main loop turn */
__attribute__((used,section(".h.main"))) void hook_main(void){
  stock_events();
  uint8_t t=TICK50, last=S.last; S.last=t;
  if(t<last){                                      /* the counter went round: 100 ms passed */
    for(slot_t *s=S.slot;s<S.slot+SLOTS;s++){ LOCK; if(s->age<2559) s->age++; if(s->since<255) s->since++; UNLOCK; }
    LOCK; if(S.left){ S.left--; S.due=1; } if(S.hold) S.hold--; UNLOCK; }
  if(READY!=1||TX_BUSY) return;                    /* never wait for the serial line */
  if(S.hello){ static const uint8_t h[3+15]={0x16,0x41,15,FORMAT,MINOR,BUILD>>8,BUILD&255,SLOTS,BUSES,0,1,'b','m','w','-','c','i','c'};
    S.hello=0; stock_send((uint8_t*)h); return; }
  if(S.hold&&S.tell){ uint8_t m[6+RULES]; int n=S.rules, bits=0;
    LOCK; S.tell=0; for(int i=0;i<n;i++){ bits|=(S.slot[SLOTS+i].down>=HELD)<<i; m[6+i]=S.slot[SLOTS+i].count; } UNLOCK;
    m[0]=0x16; m[1]=0x43; m[2]=3+n; m[3]=FORMAT; m[4]=n; m[5]=bits; stock_send(m); return; }
  if(!S.left||!S.due) return;
  S.due=0;
  uint8_t m[3+PAYLOAD], *p=m+4; int k=S.turn;      /* where the last frame was full, the next one goes on */
  for(int n=0;n<SLOTS;n++,k++){ if(k>=SLOTS) k=0; slot_t *s=&S.slot[k];
    if(k>=S.slots || !s->seen || s->since<(s->fresh?s->every:AGAIN)) continue;
    if(p+6+8>m+3+PAYLOAD) break;
    LOCK; uint32_t key=s->key; int len=s->len; p[4]=s->age/10; p[5]=len; for(int i=0;i<len;i++) p[6+i]=s->d[i]; s->fresh=0; s->since=0; UNLOCK;
    p[0]=key>>24; p[1]=key>>16; p[2]=key>>8; p[3]=key; p+=6+len; }
  S.turn=k;
  if(p==m+4) return;
  m[0]=0x16; m[1]=0x42; m[2]=p-m-3; m[3]=FORMAT; stock_send(m); }

/* Never held back: what the vendor's code or the CIC needs to run (ignition, gear, reverse, sleep, knob, the car's
 * type and number), the warnings, and from 480 on network management and diagnosis. */
static const uint16_t never[]={0x0c8,0x130,0x1b8,0x1c2,0x1d2,0x1f6,0x1f7,0x21a,0x24a,0x264,0x267,0x273,0x302,0x31d,0x336,0x365,0x36d,0x380,0x388,0x3af,0x3f9};
static void list(uint8_t *b,unsigned n,int rules){  /* b: the payload, n: its length; what is not right drops the frame */
  unsigned all=b[1], first=b[2], most=rules?RULES:SLOTS;
  if(n<3 || (n-3)%7 || all>most || first+(n-3)/7>all) return;
  slot_t *s=S.slot+(rules?SLOTS:0), *end=s+most;
  for(int set=!rules;set<2;set++){                 /* rules are all looked at before one is taken */
    slot_t *t=s+first;
    for(uint8_t *q=b+3;q<b+n;q+=7,t++){ uint32_t key=(uint32_t)q[0]<<24|q[1]<<16|q[2]<<8|q[3];
      if(!set){
        if(key>=0x480 || (q[4]&~(HOLD|7)) || !q[5] || (q[6]&~q[5])) return;
        for(unsigned i=0;i<sizeof never/2;i++) if(key==never[i]) return;
        continue; }
      LOCK; if(t->key!=key||t->mask!=q[5]||t->value!=q[6]||(rules&&t->at!=q[4])){ t->key=key; t->mask=q[5]; t->value=q[6]; t->seen=t->fresh=0; t->since=255; }
      t->every=q[4]; UNLOCK; } }
  /* those beyond a shorter list are left as they are, but forget what they heard: it would be old when they are used again */
  LOCK; for(slot_t *t=s+all;t<end;t++) t->seen=0;
  if(rules){ S.rules=all; S.tell=1; } else S.slots=all; UNLOCK; }

__attribute__((used,section(".h.cmd"))) void hook_cmd(uint8_t *b,int n){
  if(n>=7 && n==b[4]+7 && b[n-1]==0xaf && (uint8_t)stock_xor(b,n-2)==b[n-2]){
    if(b[2]==0x16 && (b[3]&0xfc)==0xc0){     /* ours, understood or not */
      if(b[4]<2||b[5]!=FORMAT) return;
      if(b[3]==0xc1||b[3]==0xc2) list(b+5,b[4],b[3]&2);
      else if(b[4]!=2) return;
      else if(b[3]==0xc0){ LOCK; S.left=b[6]*10; UNLOCK; }
      else if(b[6]<=LONGEST){ LOCK; if(!S.hold) S.tell=1; S.hold=b[6]*10; UNLOCK; }
      return; }
    if(b[2]==0x13 && b[3]==0x59 && b[4]==2) S.hello=1; }
  stock_cmd(b,n); }
