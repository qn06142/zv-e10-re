/* Single producer, single UVC consumer. State 0 idle, 1 sampling, 2 ready.
 * No trace I/O or waiting in the USB submission path. */
extern int pthread_create(unsigned long *,const void *,void *(*)(void *),void *);
extern int pthread_detach(unsigned long),usleep(unsigned);
extern char *strstr(const char *,const char *);
#define TM_PATH "/proc/tmonitor"
#define TM_MAX 3816u
static struct {u32 id,status,len; char data[TM_MAX];} tm;
static unsigned tm_state;
static char tm_buf[4096],tm_line[512];

static int tm_control(const char *mask,unsigned n){
 int fd=open(TM_PATH,1);
 if(fd<0)return -1;
 int ok=write(fd,mask,n)==(int)n;
 close(fd);
 return ok?0:-1;
}

static void tm_collect(void){
 tm.len=0;
 tm.id++;
 tm.status=0;
 if(tm_control("15",2)){tm.status=1;return;}
 usleep(35000);
 if(tm_control("0",1) && tm_control("0",1)){tm.status=2;return;}
 int fd=open(TM_PATH,0);
 if(fd<0){tm.status=3;return;}
 unsigned pos=0;
 for(unsigned block=0;block<128;block++){
  int n=read(fd,tm_buf,sizeof tm_buf);
  if(n<=0){if(n<0)tm.status|=4;close(fd);return;}
  for(int i=0;i<n;i++){
   char ch=tm_buf[i];
   if(ch!='\n'){
    if(pos<sizeof tm_line-1)tm_line[pos++]=ch;
    else tm.status|=8;
    continue;
   }
   tm_line[pos]=0;
   char *p=strstr(tm_line,"-profile user ");
   if(p && (strstr(p,"CamCor") || strstr(p,"SetImg") || strstr(p,"VD_Pos ") ||
            strstr(p,"VD_Drv ") || strstr(p,"HS3_Mai_2") || strstr(p,"SetIDTWak") ||
            strstr(p,"irq:74,") || strstr(p,"irq:75,"))){
    if(tm.len+pos+1<=TM_MAX){
     memcpy(tm.data+tm.len,tm_line,pos);
     tm.len+=pos;
     tm.data[tm.len++]='\n';
    }else tm.status|=8;
   }
   pos=0;
  }
 }
 tm.status|=8;
 close(fd);
}

static void *tm_worker(void *unused){
 (void)unused;
 for(;;){
  tm_collect();
  /* Failed disarm is sticky. Never start another window in this session. */
  if(tm.status==2){__atomic_store_n(&tm_state,4,__ATOMIC_RELEASE);return 0;}
  int failed=tm.status!=0;
  __atomic_store_n(&tm_state,2,__ATOMIC_RELEASE);
  /* Stop automatically if video has stopped requesting samples. */
  for(unsigned i=0;i<100;i++){
   if(__atomic_load_n(&tm_state,__ATOMIC_ACQUIRE)==1)break;
   usleep(2000);
  }
  if(__sync_bool_compare_and_swap(&tm_state,2,0))return 0;
  while(__atomic_load_n(&tm_state,__ATOMIC_ACQUIRE)==3)usleep(1000);
  if(failed)usleep(200000);
 }
}

static void telemetry_row(u8 *dst,u32 sequence){
 u32 fields[4]={sequence,0,16,0};
 unsigned state=__atomic_load_n(&tm_state,__ATOMIC_ACQUIRE);
 memset(dst,0,3840);
 if(state==2 && __sync_bool_compare_and_swap(&tm_state,2,3)){
  fields[1]=tm.id;
  fields[2]=tm.status;
  fields[3]=tm.len;
  memcpy(dst+24,tm.data,tm.len);
  __atomic_store_n(&tm_state,1,__ATOMIC_RELEASE);
 }else if(state==4){
  fields[2]=2;
 }else if(state==0 && __sync_bool_compare_and_swap(&tm_state,0,1)){
  unsigned long thread;
  if(pthread_create(&thread,0,tm_worker,0)){
   __atomic_store_n(&tm_state,0,__ATOMIC_RELEASE);
   fields[2]=32;
  }else pthread_detach(thread);
 }
 memcpy(dst,"ZVTM0001",8);
 memcpy(dst+8,fields,sizeof fields);
}
