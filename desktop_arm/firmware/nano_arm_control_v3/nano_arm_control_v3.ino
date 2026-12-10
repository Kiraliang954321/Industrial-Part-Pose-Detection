// V3 local supervised calibration: bounded ramp, continuous holding, no replay.
#include <Arduino.h>
#include <Servo.h>
#include <string.h>
struct Axis { uint8_t pin; uint16_t ref, hardLo, hardHi, startLo, startHi; };
constexpr Axis axes[]={{5,625,544,1200,550,740},{11,1191,650,1400,1066,1316},{6,983,650,1400,858,1108},{8,1129,650,1400,1004,1254},{12,1045,800,1290,922,1167},{10,896,700,1290,749,1044}};
constexpr uint8_t N=6;
constexpr uint32_t LEASE=4000, ARM_MS=2000, TICK_MS=20;
static Servo motors[N];
static uint16_t pos[N]={},goal[N]={},lo[N]={},hi[N]={},ref[N]={};
static uint8_t mask=0,cap=1,speed=2,pendingAxis=0;
static int8_t moving=-1;
static uint16_t pendingUs=0;
static bool armed=false,lease=false,discard=false;
static uint32_t pingAt=0,armAt=0,rampAt=0;
static char line[48];static uint8_t used=0;
static bool active(uint8_t i){return (mask & (1u<<i))!=0;}
static uint8_t countActive(){uint8_t n=0;for(uint8_t i=0;i<N;++i)if(active(i))++n;return n;}
static void halt(){
    if(moving>=0)goal[moving]=pos[moving];
    moving=-1;armed=false;
}
static void releaseAxis(uint8_t i){
    if(moving==i)halt();
    if(motors[i].attached())motors[i].detach();
    digitalWrite(axes[i].pin,LOW);pinMode(axes[i].pin,OUTPUT);
    mask &= ~(1u<<i);pos[i]=goal[i]=0;
}
static void stopAll(){
    halt();
    for(uint8_t i=0;i<N;++i){releaseAxis(i);lo[i]=axes[i].startLo;hi[i]=axes[i].startHi;ref[i]=axes[i].ref;}
    cap=1;speed=2;lease=false;
}
static bool leaseOK(){return lease && (uint32_t)(millis()-pingAt)<LEASE;}
static void tick(){
    if(lease&&!leaseOK()){stopAll();return;}
    if(armed&&(uint32_t)(millis()-armAt)>=ARM_MS)armed=false;
    if(moving<0 || (uint32_t)(millis()-rampAt)<TICK_MS)return;
    rampAt=millis(); // no catch-up burst after a delay
    const uint8_t i=uint8_t(moving);
    if(pos[i]<goal[i])pos[i]+=uint16_t(goal[i]-pos[i])<speed?goal[i]-pos[i]:speed;
    else if(pos[i]>goal[i])pos[i]-=uint16_t(pos[i]-goal[i])<speed?pos[i]-goal[i]:speed;
    motors[i].writeMicroseconds(pos[i]);
    if(pos[i]==goal[i])moving=-1;
}
static void err(const __FlashStringHelper* m){stopAll();Serial.print(F("ERR "));Serial.println(m);}
static bool parse(const char* prefix,uint16_t* out,uint8_t n){
    size_t k=strlen(prefix);if(strncmp(line,prefix,k)!=0)return false;
    const char* p=line+k;
    for(uint8_t i=0;i<n;++i){
        if(*p++!=' ')return false;
        uint16_t v=0;uint8_t digits=0;
        while(*p>='0'&&*p<='9'){if(++digits>4)return false;v=uint16_t(v*10+*p++-'0');}
        if(!digits)return false;
        out[i]=v;
    }
    return *p=='\0';
}
static void arrayOut(const __FlashStringHelper* label,const uint16_t* a){
    Serial.print(label);for(uint8_t i=0;i<N;++i){Serial.print(F(" "));Serial.print(a[i]);}
}
static void status(){
    Serial.print(F("OK STATUS MASK "));Serial.print(mask);
    Serial.print(F(" CAP "));Serial.print(cap);
    Serial.print(F(" MOV "));Serial.print(int(moving));
    Serial.print(F(" ARM "));Serial.print(armed?1:0);
    Serial.print(F(" SPEED "));Serial.print(speed);
    arrayOut(F(" POS"),pos);arrayOut(F(" GOAL"),goal);arrayOut(F(" LO"),lo);arrayOut(F(" HI"),hi);arrayOut(F(" REF"),ref);
    Serial.println(F(""));
}
static void respond(){
    tick();line[used]=0;
    uint16_t a[4]={};
    if(!strcmp(line,"INFO")){Serial.println(F("OK NANO_ARM_CONTROL V3"));return;}
    if(!strcmp(line,"STATUS")){status();return;}
    if(!strcmp(line,"STOP")){stopAll();Serial.println(F("OK STOP"));return;}
    if(!strcmp(line,"HALT")){halt();Serial.println(F("OK HALT"));return;}
    if(!strcmp(line,"PING")){lease=true;pingAt=millis();Serial.println(F("OK PING"));return;}
    if(!leaseOK()){err(F("NO_LEASE"));return;}
    if(parse("LIMIT",a,1)){
        if(mask||armed||a[0]<1||a[0]>6){err(F("LIMIT"));return;}
        cap=uint8_t(a[0]);Serial.println(F("OK LIMIT"));return;
    }
    if(parse("SPEED",a,1)){
        if(moving>=0||armed||a[0]<1||a[0]>5){err(F("SPEED"));return;}
        speed=uint8_t(a[0]);Serial.println(F("OK SPEED"));return;
    }
    // Apply a previously observed calibration only while every axis is released.
    if(parse("RANGE",a,4)){
        if(mask||armed||a[0]>=N){err(F("RANGE_LOCKED"));return;}
        uint8_t i=uint8_t(a[0]);
        if(a[1]<axes[i].hardLo||a[2]>axes[i].hardHi||a[1]>=a[2]||a[3]<a[1]||a[3]>a[2]){err(F("RANGE"));return;}
        lo[i]=a[1];hi[i]=a[2];ref[i]=a[3];Serial.println(F("OK RANGE"));return;
    }
    // Expand one boundary by at most 25us, only when at that boundary.
    if(parse("WIDEN",a,2)){
        if(a[0]>=N||a[1]>1||armed||moving>=0){err(F("WIDEN"));return;}
        uint8_t i=uint8_t(a[0]);
        if(!active(i)|| (a[1]==0?pos[i]!=lo[i]:pos[i]!=hi[i])){err(F("EDGE"));return;}
        if(a[1]==0){lo[i]=(lo[i]-axes[i].hardLo>25)?lo[i]-25:axes[i].hardLo;}
        else{hi[i]=(axes[i].hardHi-hi[i]>25)?hi[i]+25:axes[i].hardHi;}
        Serial.println(F("OK WIDEN"));return;
    }
    if(parse("ARM",a,2)){
        if(a[0]>=N||armed||moving>=0){err(F("BUSY_OR_AXIS"));return;}
        uint8_t i=uint8_t(a[0]);uint16_t v=a[1];
        if(v<lo[i]||v>hi[i]){err(F("RANGE"));return;}
        if(!active(i)&&(v!=ref[i]||countActive()>=cap)){err(F("FIRST_REF_OR_CAP"));return;}
        pendingAxis=i;pendingUs=v;armed=true;armAt=millis();
        Serial.println(F("OK ARM"));return;
    }
    if(!strcmp(line,"GO")){
        if(!armed){err(F("NOT_ARMED"));return;}
        armed=false;uint8_t i=pendingAxis;uint16_t v=pendingUs;
        if(!active(i)){
            motors[i].writeMicroseconds(v);motors[i].attach(axes[i].pin);
            if(!motors[i].attached()){err(F("ATTACH"));return;}
            pos[i]=goal[i]=v;mask|=(1u<<i);
        }else{
            goal[i]=v;if(pos[i]!=v){moving=int8_t(i);rampAt=millis();}
        }
        Serial.println(F("OK GO"));return;
    }
    if(parse("RELEASE",a,1)){
        if(a[0]>=N||armed||moving>=0){err(F("RELEASE"));return;}
        releaseAxis(uint8_t(a[0]));Serial.println(F("OK RELEASE"));return;
    }
    err(F("COMMAND"));
}
void setup(){stopAll();Serial.begin(115200);Serial.println(F("READY NANO_ARM_CONTROL V3 IDLE"));}
void loop(){
    tick();
    while(Serial.available()>0){
        tick();int b=Serial.read();
        if(b=='\r')continue;
        if(b=='\n'){if(discard)err(F("BAD_LINE"));else if(used)respond();used=0;discard=false;}
        else if(!discard){
            if(used<sizeof(line)-1&&b>=32&&b<=126)line[used++]=char(b);
            else{discard=true;stopAll();}
        }
    }
}
