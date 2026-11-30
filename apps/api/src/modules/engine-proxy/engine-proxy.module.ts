import { Module } from '@nestjs/common';

import { EngineProxyController } from './engine-proxy.controller';
import { EngineProxyService } from './engine-proxy.service';
import { ConversionsModule } from '../conversions/conversions.module';

@Module({
  controllers: [EngineProxyController],
  imports: [ConversionsModule],
  providers: [EngineProxyService],
  // The automation proxy module reuses the authenticated engine transport.
  exports: [EngineProxyService],
})
export class EngineProxyModule {}
