package com.dawn.reality;

import com.dawn.reality.config.LocalEnv;
import org.apache.dubbo.config.spring.context.annotation.EnableDubbo;
import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@EnableDubbo
@MapperScan("com.dawn.reality.mapper")
@SpringBootApplication
public class RealityApplication {

    public static void main(String[] args) {
        LocalEnv.load();
        SpringApplication.run(RealityApplication.class, args);
    }
}
