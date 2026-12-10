#pragma once
#include <cstdint>
#include <deque>
#include <string>
using __FlashStringHelper = char;
#define F(s) (s)
constexpr int LOW=0, OUTPUT=1;
inline uint32_t fakeMillis=0;
inline uint8_t lastPin=255;
inline int pinLevel=-1;
inline uint32_t millis(){return fakeMillis;}
inline void pinMode(uint8_t pin,int){lastPin=pin;}
inline void digitalWrite(uint8_t pin,int level){lastPin=pin;pinLevel=level;}
struct MockSerial {
    std::deque<unsigned char> input;
    std::string output;
    void begin(unsigned long){}
    int available(){return static_cast<int>(input.size());}
    int read(){if(input.empty())return -1;auto b=input.front();input.pop_front();return b;}
    void print(const char* s){output+=s;}
    void print(int n){output+=std::to_string(n);}
    void print(unsigned int n){output+=std::to_string(n);}
    void println(const char* s){print(s);output+="\n";}
    void println(int n){print(n);output+="\n";}
};
inline MockSerial Serial;
